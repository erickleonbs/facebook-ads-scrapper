# Facebook Ads Scrapper — Architecture

## Overview

Enterprise-grade multi-mission framework to extract Facebook Ads Library data and public corporate profile metadata. Operates without authentication using **Camoufox** (Playwright fork with binary-level fingerprint spoofing), network interception, and residential proxy rotation.

### Dual-Mode Operation

| Mode | Input | Output |
|---|---|---|
| **Ads Library** | Search query (e.g. "Departamentos en San Pedro") | `FacebookAdModel[]` — ads with archive ID, media CDN URLs, spend/impression ranges, page info |
| **Profile Metadata** | Page URL (extracted from ads or direct) | `FacebookProfileModel[]` — phone, website, bio, category, email, address, hours, followers |

---

## Layer Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                       ENTRY POINTS                          │
│  ┌──────────────────┐  ┌──────────────────────────────────┐ │
│  │   CLI (main.py)  │  │   API (FastAPI, src/api/)        │ │
│  │  --queries "..." │  │  POST /v1/scrape  GET /v1/jobs/  │ │
│  └────────┬─────────┘  └───────────────┬──────────────────┘ │
└───────────┼─────────────────────────────┼───────────────────┘
            │                             │
            ▼                             ▼
┌─────────────────────────────────────────────────────────────┐
│                    ORCHESTRATOR (main.py)                    │
│  run_scraper_sync(query, output_dir)                        │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  PHASE 1: Ads                                        │   │
│  │  run_query() → network intercept / SSR fallback      │   │
│  │  collects: unique page IDs from ad cards             │   │
│  ├──────────────────────────────────────────────────────┤   │
│  │  PHASE 2: Profiles                                   │   │
│  │  run_profile() → DOM extraction per page ID          │   │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────┐
│                    BROWSER POOL (manager.py)                 │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐                  │
│  │ Camoufox │  │ Camoufox │  │ Camoufox │  ... (N instances)│
│  │   #1     │  │   #2     │  │   #N     │                  │
│  └──────────┘  └──────────┘  └──────────┘                  │
│  acquire() / release() / close_all()                        │
└─────────────────────────────────────────────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────┐
│                   SUPPORTING LAYERS                         │
│  ┌──────────┬───────────┬──────────┬──────────┬──────────┐ │
│  │ Humanize │  Network  │  Parser  │  Safety  │ Storage  │ │
│  │ delays   │  proxy    │  graphql │  kill-   │  export  │ │
│  │ typing   │  rotator  │  fallback│  switch  │  hasher  │ │
│  │ scroll   │  intercep.│  profile │  backoff │          │ │
│  └──────────┴───────────┴──────────┴──────────┴──────────┘ │
└─────────────────────────────────────────────────────────────┘
```

---

## Detailed Layer Breakdown

### 1. Config (`src/config.py`)

Pydantic `Settings` loaded from `.env`. Key settings:

| Variable | Default | Description |
|---|---|---|
| `PROXY_ENABLED` | `false` | Enable SOCKS5/HTTP proxy |
| `PROXY_PROTOCOL` | `socks5` | Proxy protocol |
| `PROXY_STICKY_SECONDS` | `600` | Sticky session duration |
| `CAMOUFOX_HEADLESS` | `true` | Headless mode |
| `VIEWPORT_WIDTH/HEIGHT` | `1920x1080` | Viewport (randomly picked from preset on each launch) |
| `MAX_QUERIES_PER_SESSION` | `10` | Max queries in CLI mode |
| `BROWSER_POOL_SIZE` | `2` | Concurrent browser instances |
| `API_TOKENS` | `""` | Comma-separated Bearer tokens |

Viewport presets used for randomization:
```
1920x1080, 1440x900, 1366x768, 1536x864, 1280x720
```

### 2. Browser Layer (`src/browser/`)

#### manager.py — BrowserPool

Singleton pool of pre-launched Camoufox instances:

```python
pool = BrowserPool(size=2)

# On job start:
browser, context, page = pool.acquire()
try:
    run_scraper_sync(query, output_dir, browser, context, page)
finally:
    pool.release(browser_id)  # returns to pool
```

Each Camoufox instance includes:
- Anti-detection init script (spoofs `navigator.webdriver`, plugins, languages)
- Random viewport from preset
- GeoIP and humanize enabled
- Proxy configured per Camoufox instance

#### warmup.py — Session Warm-Up

Decoy navigation requests before hitting target endpoints to raise Trust Score:

```
1. facebook.com (with mouse movement + scroll)
2. static.xx.fbcdn.net CSS files (×3)
3. facebook.com/policies/cookies/
4. facebook.com/privacy/policies/
```

### 3. Humanize Layer (`src/humanize/`)

| Module | Technique | Parameters |
|---|---|---|
| `delays.py` | Gaussian sleep: $t = \max(1.0, \mathcal{N}(4.0, 1.5))$ | mean=4.0, std=1.5, min=1.0 |
| `typing.py` | Per-character keystroke with random interval | 50–150ms per char |
| `scrolling.py` | Heuristic scroll: down 200–400px, up 20–60px (30% chance) | 8 steps, 0.8–2.0s between scrolls |

### 4. Network Layer (`src/network/`)

#### proxy_rotator.py — ProxyRotator

- Round-robin proxy selection
- Sticky sessions (default 600s) — same proxy reused within a batch
- `mark_compromised()` forces immediate rotation + exponential backoff
- Returns `None` when no proxy configured (direct connection)

#### interceptor.py — Target Endpoints

```
/ads/library/async/search_ads/
/api/graphql/
profile_tile_sections
about_profile_tiles
```

These are the GraphQL endpoints that the `page.on("response")` handler listens to.

### 5. Parser Layer (`src/parser/`)

#### Data Flow

```
Network Intercept ──→ graphql.py / profile_graphql.py ──→ models.py ──→ exporter.py
     (fallback)    ──→ fallback.py / profile_fallback.py ──→ models.py ──→ exporter.py
     (DOM)         ──→ _extract_profile_from_dom() [in main.py]
```

#### models.py — Pydantic Schemas

```python
FacebookAdModel:
  ad_archive_id: str       # Unique Facebook ad identifier
  page_id: str             # Advertiser page ID
  page_name: Optional[str]
  media_cdn_urls: list[MediaCDN]
  link_url: Optional[str]
  body: Optional[str]      # Ad text
  cta_text: Optional[str]
  advertiser: Optional[str]
  started_at / ended_at: Optional[datetime]
  languages / regions: list[str]
  impressions_min/max: Optional[int]
  spend_min/max: Optional[float]
  snapshot: AdSnapshot     # Duplicated structure for data integrity
  payload_hash: str        # SHA-256 of raw payload
  raw_payload: dict        # Original JSON for audit
  scraped_at: datetime

FacebookProfileModel:
  page_id: str
  page_name: Optional[str]
  page_url: str
  phone / website_url / bio / category: Optional[str]
  email / address / hours: Optional[str]
  profile_picture_url / cover_photo_url: Optional[str]
  followers_count / likes_count: Optional[int]
  payload_hash: str
  raw_payload: dict
  scraped_at: datetime

MediaCDN:
  url: str
  width / height: Optional[int]
  mime_type: Optional[str]

AdSnapshot: (mirrors FacebookAdModel fields)
```

#### Parsers

| Parser | Source | Used For |
|---|---|---|
| `graphql.py` | `page.on("response")` intercept | Ad cards from `/ads/library/async/search_ads/` |
| `profile_graphql.py` | `page.on("response")` intercept | Profile tiles from `/api/graphql/` |
| `fallback.py` | SSR HTML regex (`__payload`, `<script>` JSON) | Ads when network intercept fails |
| `profile_fallback.py` | SSR HTML regex + field patterns | Profiles when graphql fails |
| DOM extraction (in `main.py`) | `page.evaluate()` JS | Profile fallback when SSR also fails |

### 6. Safety Layer (`src/safety/killswitch.py`)

- **Kill statuses:** HTTP 401, 403
- **Kill path patterns:** `/challenge/`
- **Exponential backoff:** $\min(300, 2^{attempt}) + U(0, 1)$ seconds
- **Login page detection:** URL patterns (`/login/`, `/checkpoint/`) + DOM check for password fields
- **Challenge detection:** `__rd_verify` marker in content, auto-retry with 3s waits

### 7. Storage Layer (`src/storage/`)

- `exporter.py` — Saves `FacebookAdModel` / `FacebookProfileModel` as JSON files
  - Ads: `{output_dir}/{ad_archive_id}_{timestamp}.json`
  - Profiles: `{output_dir}/profile_{page_name}_{timestamp}.json`
- `hasher.py` — SHA-256 of sorted JSON payload for audit trail

### 8. API Layer (`src/api/`)

| Endpoint | Method | Auth | Description |
|---|---|---|---|
| `/v1/health` | GET | No | Health check |
| `/v1/scrape` | POST | Bearer token | Submit scraping job (returns `job_id`) |
| `/v1/jobs/{job_id}` | GET | Bearer token | Poll job status + results |

**Job Manager** (`job_manager.py`):
- Max concurrent jobs: `BROWSER_POOL_SIZE` (default 2)
- Fire-and-forget via `asyncio.create_task()`
- Each job runs synchronously in a thread (`asyncio.to_thread`)
- Job state persisted to `{output_dir}/jobs/{job_id}/job.json`
- Results read from individual JSON files in the job directory

---

## Anti-Ban Stack

| Layer | Technique |
|---|---|
| **Binary** | Camoufox spoofs Canvas, AudioContext, WebGL at C++ level |
| **JS** | Init script purges `navigator.webdriver`, sets `plugins` and `languages` |
| **Network** | Residential proxy (SOCKS5) with sticky sessions + JA3 evasion |
| **Behavioral** | Gaussian delays, human keystroke, heuristic scroll, decoy warmup |
| **Detection** | Kill-switch on 401/403/challenge, exponential backoff, proxy rotation |
| **Isolation** | Random viewport per instance, per-instance `user-data-dir` |
| **No-Login** | Strict — no credentials. If login page detected, abort immediately |

---

## CLI Usage

```bash
# Ads Mode
python src/main.py --queries "Departamentos en San Pedro" "Casas en renta"

# Profile Mode (via API)
curl -X POST http://localhost:8000/v1/scrape \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"query": "https://www.facebook.com/ecoterraoficial/"}'
```

Max 10 queries per CLI session (configurable via `MAX_QUERIES_PER_SESSION`).

---

## File Structure

```
lilfy-facebook-ads-scrapper/
├── .env
├── docker-compose.yml       # Single Docker service on port 8000
├── Dockerfile               # Python 3.12-slim + Camoufox
├── pyproject.toml
├── requirements.txt
├── data/                    # Output volume
│   └── jobs/{uuid}/         # API job artifacts
├── docs/
│   └── ARCHITECTURE.md      # This file
└── src/
    ├── config.py            # Pydantic Settings
    ├── main.py              # Orchestrator + CLI
    ├── api/
    │   ├── server.py        # FastAPI app
    │   ├── auth.py          # Bearer token verification
    │   ├── job_manager.py   # Async job queue & state
    │   └── schemas.py       # Request/response models
    ├── browser/
    │   ├── manager.py       # Camoufox launcher + BrowserPool
    │   └── warmup.py        # Session warm-up
    ├── humanize/
    │   ├── delays.py        # Gaussian sleep
    │   ├── typing.py        # Human keystroke
    │   └── scrolling.py     # Heuristic scroll
    ├── network/
    │   ├── interceptor.py   # Target endpoint definitions
    │   └── proxy_rotator.py # Sticky-session proxy rotation
    ├── parser/
    │   ├── models.py        # Pydantic data models
    │   ├── graphql.py       # Ad JSON parser (network intercept)
    │   ├── fallback.py      # Ad SSR/regex fallback parser
    │   ├── profile_graphql.py    # Profile JSON parser
    │   └── profile_fallback.py   # Profile regex fallback parser
    ├── safety/
    │   ├── killswitch.py    # HTTP 401/403/challenge detection
    └── storage/
        ├── exporter.py      # Write results to disk
        └── hasher.py        # SHA-256 payload hashing
```

---

## Concurrency Model (BrowserPool)

### Before (problem)

```
Request A ──→ create_browser() → scrape → browser.close()
Request B ──→ create_browser() → scrape → browser.close()
```

Each request launches a new Chromium process. `MAX_CONCURRENT_JOBS = 2` means **2 simultaneous browser processes**, each with ~300–500 MB RAM. No reuse between requests.

### After (solution)

```
Pool pre-launches N=2 browsers at startup:
  ┌──────────┐  ┌──────────┐
  │  Camoufox │  │  Camoufox │
  │    #1     │  │    #2     │
  └──────────┘  └──────────┘

Request A ──→ acquire(#1) → scrape → release(#1)
Request B ──→ acquire(#2) → scrape → release(#2)
Request C ──→ (waits until #1 or #2 available)
```

- No Chromium launch overhead per request
- Predictable resource usage: `N × 400 MB`
- Browsers periodically recycled after N uses or on kill-switch
