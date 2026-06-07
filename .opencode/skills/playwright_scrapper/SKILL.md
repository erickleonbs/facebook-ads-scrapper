---
name: facebook-ads-scrapper
description: Enterprise-grade multi-mission framework to extract Facebook Ads Library data and public corporate profile metadata using Camoufox without authentication.
license: MIT
compatibility: opencode
metadata:
  audience: developers
  stack: python-playwright-camoufox
---

## What I do

- **Orchestrate Patches via CDP Connection:** Spin up and control fully containerized, non-vanilla browser instances via `Camoufox` mapped through the Chrome DevTools Protocol to completely purge automation leakages like `navigator.webdriver` at a binary level[cite: 1].
- **Execute Dual-Mode Task Routing:** Automatically parse incoming parameter payloads to route the runtime execution flow into one of two specialized extraction pipelines:
  1. *Ads Library Mode:* If the input is a text string (search query), navigate to the Ads Library search engine[cite: 1].
  2. *Profile Metadata Mode:* If the input is a valid Facebook URL, navigate straight to the business page profile to capture public corporate attributes (Phone, Website, Bio, and Category).
- **Enforce a Strict 10-Unit Execution Cap:** Track and restrict extraction to exactly **10 sequential units** (either queries or profile URLs) per container lifecycle[cite: 1]. Once the tenth unit resolves, it triggers a controlled graceful shutdown (`exit 0`) inside `main.py` to protect residential proxy health[cite: 1].
- **Perform Low-Level Data Interception:** Bypass volatile and heavily mutated DOM/CSS front-end elements entirely[cite: 1]. I actively listen to network responses (`page.on("response")`) targeting Facebook's asynchronous endpoints (`/async/search_ads/`, `/api/graphql/`, and `profile_tile_sections`) to pull raw, structured JSON data strings directly[cite: 1].
- **Inject Non-Deterministic Humanoid Noise:** Mitigate heuristic bot detection and behavioral clustering by enforcing mathematical randomness on inputs[cite: 1]:
  - *Gaussian Delays:* All interaction pauses follow a non-deterministic distribution curve: $t = \max(1.0, \mathcal{N}(4.0, 1.5))$[cite: 1].
  - *Human Keystrokes:* Text fields are focused and typed using variable hardware intervals between 50ms and 150ms per character[cite: 1].
  - *Heuristic Scrolling:* Page scrolling mimics manual review by executing alternating, staggered vertical jumps (e.g., down 300px, wait, up 40px)[cite: 1].
- **Anonymize Network Footprints:** Route 100% of outbound connections through SOCKS5/HTTPS Rotating Residential Proxies utilizing *sticky sessions* ($\ge 600\text{ seconds}$)[cite: 1]. I force WebRTC protection (`disable_non_proxied_udp`) to avoid local infrastructure IP leaks[cite: 1].
- **Run Multi-Layer Session Warm-Ups:** Elevate the context's *Trust Score* by executing decoy navigation requests (fetching baseline assets, CSS, and fonts) before hitting target endpoints, avoiding "cold" data requests.
- **Ensure Diverse Hardware Signatures:** Force random generation of real-world viewport dimensions from presets (`1920x1080`, `1440x900`, `1366x768`) and isolate user data directories (`user-data-dir`) on every container boot, ensuring concurrent scraper instances never emit identical hardware signatures.
- **Normalize and Validate Data Output:** Process raw intercepted JSON streams, structure fields under strict **Pydantic schemas** (`FacebookAdModel` or `FacebookProfileModel`), calculate a unique SHA-256 payload hash for change auditing, and write clean files locally into the mounted `/data` volume[cite: 1].

## When to use me

Use this skill when you need an enterprise-grade, highly resilient data pipeline designed to scale lead generation, competitor auditing, or real estate market analysis through the Facebook Ads Library and public Facebook Profiles without burning infrastructure or budget[cite: 1].

Invoke this skill specifically when:
- You need to perform targeted extractions **without user authentication (No-Login flow)** to eliminate the overhead, cost, and high ban rates of managing burner Facebook profiles[cite: 1].
- You need to enrich an existing list of B2B lead URLs by extracting their verified contact numbers, external websites, and public bio descriptions directly from their Facebook Pages.
- You require a production-ready, fully dockerized workspace that isolates network routing and runs identically across local development machines or cloud orchestrators.
- Your automated workflows require a reliable mechanism to parse Meta's raw data backends while smoothly surviving constant visual CSS updates and front-end interface changes[cite: 1].

### Kill-Switch Behavior & Prompts
This skill acts as a protective shield. If an HTTP `401`/`403` error is captured, or if a response URL redirects toward a Facebook security checkpoint (`/challenge/`), I will immediately freeze the active thread, flush session cookies, flag the current proxy node as compromised, and bubble up a `ProxyRotationException` to the orchestrator[cite: 1]. 

*Ask clarifying questions if the targeted inputs array, proxy credential strings, or volume mount directories are missing from the execution environment prompt[cite: 1].*