import argparse
import asyncio
import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime
from typing import Optional

from src.config import settings
from src.browser.manager import create_browser
from src.browser.warmup import warmup_session
from src.network.proxy_rotator import ProxyRotator
from src.humanize.delays import sleep_gaussian
from src.humanize.typing import human_keystroke
from src.humanize.scrolling import heuristic_scroll
from src.parser.graphql import parse_ad_card
from src.parser.fallback import extract_payload_from_html
from src.parser.profile_graphql import parse_profile_tiles
from src.parser.profile_fallback import extract_profile_from_html
from src.parser.models import FacebookAdModel, AdSnapshot, MediaCDN, FacebookProfileModel
from src.storage.hasher import hash_payload
from src.storage.exporter import export_ad, export_profile
from src.safety.killswitch import (
    check_response,
    KillSwitchError,
    should_backoff,
)
from src.profile.graph_api import fetch_profile as fetch_profile_graph
from src.ads.graph_api import search_ads as graph_search_ads
from src.storage.scraped_cache import is_cached, add_to_cache, load_cache

LOGIN_URL = "https://www.facebook.com/login"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")

ADS_LIBRARY_URL = "https://www.facebook.com/ads/library/"

LOGIN_LANDING_KEYWORDS = {  # after login we should NOT see these
    "iniciar sesión", "log in", "crear cuenta nueva", "create new account",
    "explora lo que más te gusta", "explore what you like most",
    "¿olvidaste la cuenta?", "forgot password",
}


def _is_logged_in(page) -> bool:
    try:
        url = str(page.url).lower()
        if "/login" in url or "login.php" in url:
            return False
        body = (page.evaluate("document.body.innerText.substring(0, 1000)") or "").lower()
        for kw in LOGIN_LANDING_KEYWORDS:
            if kw in body and page.evaluate("document.querySelector('input[name=\"email\"]')"):
                return False
        return True
    except Exception:
        return False


def login_to_facebook(page) -> bool:
    if not settings.has_credentials:
        logger.info("No FB_EMAIL/FB_PASSWORD configured, skipping login")
        return False

    if _is_logged_in(page):
        logger.info("Already logged in to Facebook")
        return True

    logger.info("Logging into Facebook as %s...", settings.fb_email)
    try:
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
        sleep_gaussian(mean=3.0, std=1.0, min_val=1.5)

        page.evaluate(
            """(email, password) => {
                const emailInput = document.querySelector('input[name="email"], input[id*="email"], input[type="text"]');
                const passInput = document.querySelector('input[name="pass"], input[id*="pass"], input[type="password"]');
                if (emailInput) emailInput.value = email;
                if (passInput) passInput.value = password;
            }""",
            settings.fb_email,
            settings.fb_password,
        )
        sleep_gaussian(mean=1.5, std=0.5, min_val=0.8)

        page.evaluate("""() => {
            const btn = document.querySelector('button[name="login"], button[type="submit"], input[type="submit"]');
            if (btn) btn.click();
        }""")
        sleep_gaussian(mean=5.0, std=1.5, min_val=3.0)

        try:
            page.wait_for_function(
                "!document.querySelector('input[name=\"email\"]')",
                timeout=15000,
            )
        except Exception:
            pass

        body_text = (page.evaluate("document.body.innerText") or "").lower()
        for kw in LOGIN_LANDING_KEYWORDS:
            if kw in body_text and page.evaluate("document.querySelector('input[name=\"email\"]')"):
                logger.warning("Login likely failed — still on login page")
                return False

        logger.info("Login successful")
        return True
    except Exception as e:
        logger.error("Login failed: %s", e)
        return False

RESULT_COUNT_RE = re.compile(
    r'(?:~|alrededor de|about)\s*([\d,]+)\s*(?:resultados?|anuncios?|results?|ads?)',
    re.IGNORECASE,
)

MAX_SCROLLS = 150
STALE_SCROLL_LIMIT = 10


def _find_raw_page_profile_uri(raw: dict) -> str:
    try:
        snap = raw.get("adCard", {}).get("collateral", {}).get("snapshot", {})
        return snap.get("pageProfileURI") or snap.get("page_profile_uri") or ""
    except Exception:
        return ""


def _extract_result_count(page) -> int | None:
    try:
        title = page.evaluate("document.title")
        match = RESULT_COUNT_RE.search(title)
        if match:
            return int(match.group(1).replace(",", ""))
    except Exception:
        pass
    try:
        text = page.evaluate("document.body.innerText.substring(0, 2000)")
        match = RESULT_COUNT_RE.search(text)
        if match:
            return int(match.group(1).replace(",", ""))
    except Exception:
        pass
    return None


MONTHS_ES = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12,
}

def _parse_date_es(text: str) -> Optional[datetime]:
    if not text:
        return None
    text = text.strip().lower()
    try:
        parts = text.split()
        if len(parts) == 3:
            day = int(parts[0])
            month = MONTHS_ES.get(parts[1][:3])
            year = int(parts[2])
            if month:
                return datetime(year, month, day)
    except (ValueError, IndexError):
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        pass
    return None


def process_ad_payload(raw: dict, output_dir: str, page_data: dict[str, dict]) -> int:
    card = parse_ad_card(raw)
    if not card:
        return 0

    payload_hash = hash_payload(raw)

    media = [MediaCDN(**m) for m in card.get("media_cdn_urls", [])]

    started_dt = _parse_date_es(card.get("started_at"))
    ended_dt = _parse_date_es(card.get("ended_at"))

    snapshot = AdSnapshot(
        ad_archive_id=card["ad_archive_id"],
        page_id=card.get("page_id"),
        page_name=card.get("page_name"),
        media_cdn_urls=media,
        link_url=card.get("link_url"),
        body=card.get("body"),
        cta_text=card.get("cta_text"),
        advertiser=card.get("advertiser"),
        started_at=started_dt,
        ended_at=ended_dt,
        languages=card.get("languages", []),
        regions=card.get("regions", []),
        impressions_min=card.get("impressions_min"),
        impressions_max=card.get("impressions_max"),
        spend_min=card.get("spend_min"),
        spend_max=card.get("spend_max"),
    )

    puri = _find_raw_page_profile_uri(raw)

    model = FacebookAdModel(
        ad_archive_id=card["ad_archive_id"],
        page_id=card.get("page_id"),
        page_name=card.get("page_name"),
        page_url=puri or None,
        media_cdn_urls=media,
        link_url=card.get("link_url"),
        body=card.get("body"),
        cta_text=card.get("cta_text"),
        advertiser=card.get("advertiser"),
        started_at=started_dt,
        ended_at=ended_dt,
        languages=card.get("languages", []),
        regions=card.get("regions", []),
        impressions_min=card.get("impressions_min"),
        impressions_max=card.get("impressions_max"),
        spend_min=card.get("spend_min"),
        spend_max=card.get("spend_max"),
        snapshot=snapshot,
        payload_hash=payload_hash,
        raw_payload=raw,
    )

    path = export_ad(model, output_dir)
    logger.info("Exported ad %s -> %s", model.ad_archive_id, path)

    pname = (card.get("page_name") or "").strip()
    if not pname:
        return 1
    pid = card.get("page_id") or ""
    platforms = card.get("platforms", ["Facebook"])
    key = pid if pid else _normalize_page_name(pname)
    if key:
        if key not in page_data:
            page_data[key] = {"page_name": pname, "page_url": puri, "page_id": pid, "platforms": platforms, "ads_count": 0}
        page_data[key]["ads_count"] += 1
    return 1


def process_profile_payload(raw: dict, output_dir: str) -> int:
    parsed = parse_profile_tiles(raw)
    if not parsed:
        return 0

    payload_hash = hash_payload(raw)

    page_url = f"https://www.facebook.com/{parsed['page_id']}"

    model = FacebookProfileModel(
        page_id=parsed["page_id"],
        page_name=parsed.get("page_name"),
        page_url=page_url,
        phone=parsed.get("phone"),
        website_url=parsed.get("website_url"),
        bio=parsed.get("bio"),
        category=parsed.get("category"),
        email=parsed.get("email"),
        address=parsed.get("address"),
        hours=parsed.get("hours"),
        profile_picture_url=parsed.get("profile_picture_url"),
        cover_photo_url=parsed.get("cover_photo_url"),
        followers_count=parsed.get("followers_count"),
        likes_count=parsed.get("likes_count"),
        payload_hash=payload_hash,
        raw_payload=raw,
    )

    path = export_profile(model, output_dir)
    logger.info("Exported profile %s -> %s", model.page_id, path)
    return 1


CHALLENGE_MARKER = "__rd_verify"
AD_ARCHIVE_RE = re.compile(r'"ad_archive_id"')

LOGIN_PAGE_NAMES = {
    "iniciar sesión", "explora lo que más te gusta", "¿olvidaste la cuenta?",
    "crear cuenta nueva", "facebook", "explora lo que más te gusta.",
    "iniciar sesión.", "explore what you like most", "log in",
    "create new account", "forgot password", "registrarte", "sign up",
}

LOGIN_PAGE_KEYWORDS = {
    "iniciar sesión", "crear cuenta nueva", "explora lo que",
    "explore what you", "log in", "create new account",
    "¿olvidaste la cuenta?", "forgot password",
}

PAGE_UNAVAILABLE_PHRASES = [
    "esta página no está disponible",
    "la página a la que intentas acceder no está disponible actualmente",
    "this content isn't available",
    "this page isn't available",
    "the page you requested was not found",
    "page not found",
    "contenido no disponible",
    "no disponible actualmente",
    "es posible que el enlace esté dañado",
    "the link may be broken",
    "página no encontrada",
]

PAGE_UNAVAILABLE_URL_PATTERNS = [
    "/notfound",
    "/404",
    "content_not_available",
    "unavailable",
]


def _is_login_page(page) -> bool:
    try:
        url = str(page.url).lower()
        if "/login/" in url or "/checkpoint/" in url or "login.php" in url:
            logger.info("Login page detected (URL: %s)", url)
            return True

        has_login_form = page.evaluate("""() => {
            const inputs = document.querySelectorAll('input[type="password"], input[name="pass"], input[id*="pass"]');
            if (inputs.length === 0) return false;
            const body = document.body.innerText.toLowerCase();
            const login_phrases = ['inicia sesión', 'iniciar sesión', 'crear cuenta nueva', 'log in', 'create new account'];
            return login_phrases.some(p => body.includes(p));
        }""")
        if has_login_form:
            logger.info("Login page detected (login form present)")
            return True

        return False
    except Exception:
        return False


def _is_private_page(page) -> bool:
    try:
        url = str(page.url).lower()
        for pattern in PAGE_UNAVAILABLE_URL_PATTERNS:
            if pattern in url:
                logger.info("Private/unavailable page detected (URL pattern: %s)", pattern)
                return True
    except Exception:
        pass

    try:
        title = page.evaluate("document.title")
        if title and any(p in title.lower() for p in PAGE_UNAVAILABLE_PHRASES):
            logger.info("Private/unavailable page detected (title: %s)", title)
            return True
    except Exception:
        pass

    try:
        content = page.evaluate("document.body.innerText.substring(0, 500)")
        if content and any(p in content.lower() for p in PAGE_UNAVAILABLE_PHRASES):
            logger.info("Private/unavailable page detected (body content match)")
            return True
    except Exception:
        pass

    return False


def _normalize_page_name(name: str) -> str:
    name = name.strip().rstrip(".,;!?").strip()
    name = name.strip()
    return name.lower()


def _handle_challenge(page) -> bool:
    for _ in range(3):
        if CHALLENGE_MARKER in page.content():
            logger.info("Challenge detected, waiting for auto-resolve...")
            page.wait_for_timeout(3000)
            try:
                page.wait_for_function(
                    "!document.body.innerText.includes('__rd_verify')",
                    timeout=10000,
                )
            except Exception:
                pass
            page.goto(ADS_LIBRARY_URL, wait_until="domcontentloaded", timeout=30000)
            sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)
        else:
            return True
    return CHALLENGE_MARKER not in page.content()


def _extract_ads_from_dom(page, use_text_content: bool = False) -> list[dict]:
    try:
        cards = page.evaluate("""(useTextContent) => {
            const result = [];
            const text = useTextContent ? (document.body.textContent || '') : (document.body.innerText || '');
            const lines = text.split('\\n').map(l => l.trim()).filter(l => l.length > 0);

            const idIndices = [];
            for (let i = 0; i < lines.length; i++) {
                if (lines[i].startsWith('Identificador de la biblioteca:')) {
                    idIndices.push(i);
                }
            }

            for (let k = 0; k < idIndices.length; k++) {
                const idIdx = idIndices[k];
                const idLine = lines[idIdx];
                const idMatch = idLine.match(/Identificador de la biblioteca:\\s*(\\S+)/);
                if (!idMatch) continue;
                const adArchiveID = idMatch[1];
                
                const nextIdIdx = k + 1 < idIndices.length ? idIndices[k + 1] : lines.length;

                let pageName = '';
                let bodyParts = [];
                let startedAt = '';
                let platforms = [];

                // Date: check lines after the identifier
                for (let i = idIdx + 1; i < Math.min(idIdx + 5, nextIdIdx); i++) {
                    const l = lines[i] || '';
                    if (l.includes('circulaci\\u00f3n') || l.includes('circulacion')) {
                        const m = l.match(/desde(?: el)?\\s*(.+)/);
                        if (m) startedAt = m[1].trim();
                        break;
                    }
                }

                // Platforms: check lines around the identifier (Plataformas section)
                for (let i = idIdx; i < Math.min(idIdx + 8, nextIdIdx); i++) {
                    const l = lines[i] || '';
                    if (l === 'Plataformas' || l === 'Platforms') {
                        for (let j = i + 1; j < Math.min(i + 5, nextIdIdx); j++) {
                            const p = lines[j] || '';
                            if (p === '\\u200b' || p.length < 2) continue;
                            if (p.includes(':') || p.includes('Identificador') || p.includes('circulaci')) break;
                            platforms.push(p);
                        }
                        break;
                    }
                }
                if (platforms.length === 0) platforms.push('Facebook');

                // Look before this identifier for page name and body
                const prevIdIdx = k > 0 ? idIndices[k - 1] : 0;
                const sectionStart = prevIdIdx;
                const sectionEnd = idIdx;

                let pubIdx = -1;
                for (let i = sectionStart; i < sectionEnd; i++) {
                    if (lines[i] === 'Publicidad' || lines[i] === 'Advertisement' || lines[i] === 'Ad') {
                        pubIdx = i;
                        break;
                    }
                }

                if (pubIdx >= 0) {
                    if (pubIdx > sectionStart) pageName = lines[pubIdx - 1];
                    for (let i = pubIdx + 1; i < sectionEnd; i++) {
                        const l = lines[i];
                        if (l.startsWith('http') || l.startsWith('@') || l.startsWith('#')) continue;
                        bodyParts.push(l);
                    }
                } else {
                    for (let i = sectionEnd - 1; i >= sectionStart; i--) {
                        const l = lines[i];
                        if (l.includes('Activo') || l.includes('Eliminar') || l === '\\u200b') continue;
                        if (!pageName && l.length > 1 && l.length < 80) pageName = l;
                        else if (l.length > 5) bodyParts.unshift(l);
                    }
                }

                result.push({
                    adArchiveID: adArchiveID,
                    pageName: pageName,
                    body: bodyParts.join(' ').substring(0, 2000),
                    startedAt: startedAt,
                    platforms: platforms,
                    languages: [],
                    regions: [],
                });
            }
            return result;
        }""", use_text_content)

        if cards:
            logger.info("Extracted %d ad cards from DOM", len(cards))
        return cards or []

    except Exception as e:
        logger.error("DOM extraction failed: %s", e)
        return []


SSR_SEARCH_PATTERNS = [
    '"search_results_connection"',
    '"ad_library_search"',
    '"collated_results"',
    '"adArchiveID"',
    '"ad_archive_id"',
]

def _extract_ads_from_ssr(html: str) -> list[dict]:
    for pattern in SSR_SEARCH_PATTERNS:
        cards = _try_extract_by_pattern(html, pattern)
        if cards:
            logger.info("Extracted %d ad cards from SSR using pattern '%s'", len(cards), pattern)
            return cards

    try:
        from src.parser.fallback import extract_payload_from_html
        payload = extract_payload_from_html(html)
        if payload:
            cards = _extract_cards_from_any(payload)
            if cards:
                logger.info("Extracted %d ad cards from fallback parser", len(cards))
                return cards
    except Exception:
        pass

    logger.warning("No ad data patterns found in SSR HTML")
    return []


def _try_extract_by_pattern(html: str, pattern: str) -> list[dict]:
    results = []
    idx = html.find(pattern)
    if idx < 0:
        return results

    brace_start = html.rfind('{', 0, idx)
    if brace_start < 0:
        return results

    depth = 0
    end = brace_start
    for i, ch in enumerate(html[brace_start:]):
        if ch == '{': depth += 1
        elif ch == '}': depth -= 1
        if depth == 0:
            end = brace_start + i + 1
            break

    try:
        data = json.loads(html[brace_start:end])
    except json.JSONDecodeError:
        return results

    return _extract_cards_from_any(data)


def _extract_cards_from_any(data: dict) -> list[dict]:
    results = []

    paths = [
        ["search_results_connection", "edges"],
        ["data", "viewer", "ad_library_search", "search_results", "edges"],
        ["data", "viewer", "ad_library_search", "edges"],
    ]

    for p in paths:
        cursor = data
        for key in p:
            cursor = cursor.get(key) if isinstance(cursor, dict) else None
            if cursor is None:
                break
        if isinstance(cursor, list):
            edges = cursor
            break
    else:
        edges = data.get("edges") if isinstance(data, dict) else None

    if not isinstance(edges, list):
        return results

    for edge in edges:
        node = edge.get("node", edge) if isinstance(edge, dict) else edge
        if not isinstance(node, dict):
            continue
        for item in node.get("collated_results", [node]):
            snap = item.get("snapshot") or item
            body_val = snap.get("body", "")
            if isinstance(body_val, dict):
                body_text = body_val.get("text", "")
            elif isinstance(body_val, str):
                body_text = body_val
            else:
                body_text = ""
            page_uri = snap.get("pageProfileURI") or snap.get("page_profile_uri") or item.get("page_profile_uri") or ""
            ad_id = snap.get("adArchiveID") or item.get("ad_archive_id") or snap.get("adArchiveId") or snap.get("id")
            if not ad_id:
                continue
            card = {
                "adArchiveID": ad_id,
                "pageID": snap.get("pageID") or item.get("page_id"),
                "pageName": snap.get("pageName") or item.get("page_name"),
                "pageProfileURI": page_uri,
                "mediaCDNURLs": [
                    {"uri": m.get("uri"), "width": m.get("width"), "height": m.get("height"), "mimeType": m.get("mimeType")}
                    for m in (snap.get("mediaCDNURLs") or [])
                ],
                "linkURL": snap.get("linkURL"),
                "body": body_text,
                "ctaText": snap.get("ctaText"),
                "advertiser": item.get("advertiser") or snap.get("byline"),
                "startedAt": snap.get("startedAt"),
                "endedAt": snap.get("endedAt"),
                "impressions": {"min": (snap.get("impressions") or {}).get("min"), "max": (snap.get("impressions") or {}).get("max")},
                "spend": {"min": (snap.get("spend") or {}).get("min"), "max": (snap.get("spend") or {}).get("max")},
            }
            if card["adArchiveID"]:
                results.append(card)
    return results


COUNTRY_LABEL_MAP = {
    "MX": "México",
    "US": "Estados Unidos",
    "ES": "España",
    "CO": "Colombia",
    "AR": "Argentina",
    "CL": "Chile",
    "PE": "Perú",
}


def _select_all_ads(page) -> bool:
    for attempt_combo in range(3):
        try:
            combo_clicked = page.evaluate("""() => {
                const combos = document.querySelectorAll('[role="combobox"]');
                const combo = combos.length > 1 ? combos[1] : combos[0];
                if (!combo || combo.offsetParent === null) return false;
                const evt = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
                combo.dispatchEvent(evt);
                return true;
            }""")
            if not combo_clicked:
                sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)
                continue
            sleep_gaussian(mean=1.5, std=0.3, min_val=0.8)

            option_clicked = page.evaluate("""() => {
                const items = document.querySelectorAll('[role="gridcell"], [role="option"], [role="menuitemradio"], [role="radio"], span');
                for (const item of items) {
                    const t = (item.textContent || '').trim();
                    if ((t === 'All ads' || t === 'Todos los anuncios') && item.offsetParent !== null) {
                        const evt = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
                        item.dispatchEvent(evt);
                        return true;
                    }
                }
                return false;
            }""")
            if option_clicked:
                logger.info("Selected All ads from combobox")
                sleep_gaussian(mean=1.5, std=0.3, min_val=0.8)
                still_all = page.evaluate("""() => {
                    const combos = document.querySelectorAll('[role="combobox"]');
                    const combo = combos.length > 1 ? combos[1] : combos[0];
                    const t = combo ? (combo.textContent || '') : '';
                    return t.includes('All ads') || t.includes('Todos los anuncios');
                }""")
                if still_all:
                    return True
                logger.warning("Combobox reverted, re-selecting...")
            else:
                page.keyboard.press("Escape")
                sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)
        except Exception as e:
            logger.warning("Combobox attempt %d failed: %s", attempt_combo, e)
    return False


def _go_to_search_url(page, query: str, country: str = "MX", ad_type: str = "all") -> bool:
    page.goto(ADS_LIBRARY_URL, wait_until="domcontentloaded", timeout=30000)
    sleep_gaussian(mean=5.0, std=1.5, min_val=3.0)

    current = (page.url or "").lower()
    if "/ads/library/" not in current:
        logger.warning("Redirected away from Ads Library (%s), aborting", current[:80])
        return False

    _dismiss_login_modal(page)
    sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)

    _select_all_ads(page)
    _dismiss_overlays(page)
    _dismiss_login_modal(page)

    # type query into the search input
    for label in ["Search by keyword or", "Buscar por palabra clave o", "Search by", "Buscar"]:
        try:
            box = page.get_by_role("searchbox", name=label)
            box.first.click(timeout=3000)
            box.first.fill(query)
            box.first.press("Enter")
            logger.info("Search submitted for: %s", query)
            sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)
            _wait_for_results(page)
            return True
        except Exception:
            continue

    # fallback: type directly
    logger.warning("No searchbox found, typing directly")
    sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)
    page.evaluate("""(text) => {
        const inputs = document.querySelectorAll('input:not([type="radio"]):not([type="checkbox"])');
        for (const inp of inputs) {
            if (inp.offsetParent === null) continue;
            const ph = (inp.placeholder || '').toLowerCase();
            const aria = (inp.getAttribute('aria-label') || '').toLowerCase();
            if (ph.includes('search') || ph.includes('buscar') || ph.includes('keyword')
                || aria.includes('search') || aria.includes('buscar') || aria.includes('keyword')) {
                inp.value = text;
                inp.dispatchEvent(new Event('input', { bubbles: true }));
                inp.dispatchEvent(new Event('change', { bubbles: true }));
                inp.focus();
                return true;
            }
        }
        return false;
    }""", query)
    page.keyboard.press("Enter")
    sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)
    _wait_for_results(page)
    return True


def _wait_for_results(page, timeout: int = 30) -> bool:
    for i in range(timeout):
        try:
            has_content = page.evaluate("""() => {
                const text = document.body.innerText || '';
                if (text.includes('Identificador de la biblioteca') || text.includes('ad_archive_id') || text.includes('adArchiveID')) return true;
                const results = text.match(/([\\d,.]+)\\s*(resultados?|anuncios?|results?|ads?)/i);
                if (results) return true;
                return false;
            }""")
            if has_content:
                logger.info("Results detected after ~%ds", i + 1)
                sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)
                return True
        except Exception:
            pass
        page.wait_for_timeout(1000)
    logger.warning("Timed out waiting for results after %ds", timeout)
    return False





def _is_facebook_api_url(url: str) -> bool:
    patterns = [
        ".facebook.com/",
        ".fbcdn.net/",
        "graphql",
        "/api/",
        "async/",
        "search_ads",
        "ad_library",
        "facebook.",
        "/ads/",
    ]
    return any(p in url for p in patterns)


def nav_to_ads_library(page) -> None:
    page.goto(ADS_LIBRARY_URL, wait_until="domcontentloaded", timeout=30000)
    sleep_gaussian(mean=3.0, std=1.0, min_val=1.5)


def run_query(
    page,
    query: str,
    output_dir: str,
    page_data: dict[str, dict],
    attempt: int = 0,
    country: str = "MX",
    ad_type: str = "all",
) -> tuple[int, int | None]:
    try:
        on_ads = _go_to_search_url(page, query, country=country, ad_type=ad_type)
        if not on_ads:
            return 0, None

        if not _handle_challenge(page):
            logger.warning("Challenge could not be resolved for query '%s'", query)
            return 0, None

        ads_found = 0
        total_available = _extract_result_count(page)
        if total_available:
            logger.info("Total results available: ~%d", total_available)

        def ad_response_handler(response):
            nonlocal ads_found
            if check_response(response):
                raise KillSwitchError(f"Kill-switch triggered by {response.url}")
            if response.status != 200:
                return
            url = str(response.url)
            if not _is_facebook_api_url(url):
                return
            ct = response.headers.get("content-type", "")
            if ct and not any(t in ct for t in ["json", "javascript", "text", "application/"]):
                return
            try:
                data = response.json()
            except Exception:
                return
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict):
                        found = process_ad_payload(item, output_dir, page_data)
                        if found:
                            ads_found += found
            elif isinstance(data, dict):
                found = process_ad_payload(data, output_dir, page_data)
                if found:
                    ads_found += found

        page.on("response", ad_response_handler)

        try:
            _dismiss_overlays(page)

            # Initial extraction of visible ad cards from the DOM
            dom_cards = _extract_ads_from_dom(page)
            for card in dom_cards:
                cid = card.get("adArchiveID")
                if cid:
                    ads_found += process_ad_payload(
                        {"adCard": {"collateral": {"snapshot": card}}},
                        output_dir, page_data,
                    )

            # Fallback: SSR extraction if DOM found nothing
            if not dom_cards:
                html = page.content()
                ssr_cards = _extract_ads_from_ssr(html)
                for card in ssr_cards:
                    ads_found += process_ad_payload(
                        {"adCard": {"collateral": {"snapshot": card}}},
                        output_dir, page_data,
                    )

            # --- FAST PAGINATION LOOP ---
            if ads_found > 0 or dom_cards or total_available:
                from src.humanize.scrolling import fast_pagination

                def _extract_after_scroll(p, _scroll_count):
                    nonlocal ads_found
                    new_cards = _extract_ads_from_dom(p)
                    for card in new_cards:
                        cid = card.get("adArchiveID")
                        if cid:
                            ads_found += process_ad_payload(
                                {"adCard": {"collateral": {"snapshot": card}}},
                                output_dir, page_data,
                            )

                pages_done = fast_pagination(
                    page, max_pages=100, on_page=_extract_after_scroll,
                )
                logger.info(
                    "Pagination complete: %d pages, total ads: %d",
                    pages_done, ads_found,
                )

            logger.info("Query complete: %d ads found, %d unique pages", ads_found, len(page_data))
        finally:
            page.remove_listener("response", ad_response_handler)

        return ads_found, total_available

    except KillSwitchError:
        raise
    except Exception as e:
        logger.error("Query '%s' failed (attempt %d): %s", query, attempt, e)
        raise


def _extract_profile_from_instagram(page, hint_name: str = "") -> dict:
    try:
        data = page.evaluate("""() => {
            const body = document.body.innerText;
            const lines = body.split('\\n').map(l => l.trim()).filter(l => l.length > 0);
            const result = { phone: null, website_url: null, bio: null, category: null,
                             email: null, address: null, hours: null, followers_count: null,
                             likes_count: null, page_name: null };

            let nameFound = false;
            let bioLines = [];

            for (let i = 0; i < lines.length; i++) {
                const l = lines[i];

                // Skip login/signup noise
                if (['Registrarte', 'Iniciar sesión', 'Sign up', 'Log in', 'English', 'Español',
                    'Facebook', 'Instagram', 'Meta', 'Acerca de', 'Blog', 'Empleo', 'Ayuda', 'API',
                    'Privacidad', 'Condiciones', 'Ubicaciones', 'Instagram Lite', 'Threads',
                    'Subir', 'Buscar', 'Explorar'].includes(l)) continue;
                if (l.startsWith('http') || l.startsWith('@') || l.startsWith('#')) continue;
                if (l.match(/^[\\d,.kmb+]*(seguidores?|followers?|siguiendo|following|publicaciones|posts)$/i)) continue;
                if (l.match(/^\\d+[\\.,]?\\d*$/) || l.length < 2) continue;

                // Detect follower count: "1,234 seguidores" or "1,234 followers"
                const flwMatch = l.match(/^([\\d.]+[\\.,kmb]?)\\s*(seguidores?|followers?)/i);
                if (flwMatch) {
                    const num = parseFloat(flwMatch[1].replace(/[.,]/g, ''));
                    result.followers_count = isNaN(num) ? null : num;
                    continue;
                }

                // Detect following count
                const flgMatch = l.match(/^([\\d.]+[\\.,kmb]?)\\s*(siguiendo|following)/i);
                if (flgMatch) continue;

                // Detect website in bio (often a line with a URL or a word with dots)
                if (l.includes('.') && !l.includes(' ') && l.length < 50 && !l.endsWith('.') && !l.includes('@')) {
                    result.website_url = l;
                    continue;
                }

                // First meaningful name: take the earliest non-junk line
                if (!nameFound && l.length > 1 && l.length < 80) {
                    result.page_name = l;
                    nameFound = true;
                    continue;
                }

                // Collect bio text (after name, before followers)
                if (nameFound && !result.bio && l.length > 5) {
                    bioLines.push(l);
                }
            }

            if (bioLines.length > 0) {
                result.bio = bioLines.join(' ').substring(0, 500);
            }

            if (!result.page_name) {
                result.page_name = '';
            }

            return result;
        }""")
        if data and not data.get("page_name"):
            data["page_name"] = hint_name
        return data or {}
    except Exception:
        return {}


def _extract_profile_from_dom(page, page_id: str, hint_name: str = "") -> dict:
    if _is_private_page(page):
        return {}

    data = page.evaluate("""() => {
        const body = document.body.innerText;
        const result = { phone: null, website_url: null, bio: null, category: null,
                         email: null, address: null, hours: null, followers_count: null,
                         likes_count: null, page_name: null };

        const lines = body.split('\\n').map(l => l.trim()).filter(l => l);

        for (let i = 0; i < lines.length; i++) {
            const l = lines[i];
            if (!result.website_url && l.length > 3 && l.includes('.') && !l.includes(' ') && !l.includes('@'))
                result.website_url = l;
            if (l.includes('·') && l.length > 5 && !l.toLowerCase().includes('cookie') && !l.toLowerCase().includes('privac'))
                result.category = l;
            const flw = l.match(/^(\\d+[\\.,]?\\d*)\\s*(seguidor|follower)/i);
            if (flw) result.followers_count = parseInt(flw[1].replace(/[.,]/g, '')) || null;
            if (l.toLowerCase().includes('detalles') && i + 1 < lines.length)
                result.bio = lines[i + 1];
        }

        for (const l of lines) {
            if (l.length > 3 && !l.startsWith('http') && l !== 'Fotos' && l !== 'Videos'
                && !l.startsWith('Iniciar') && !l.startsWith('Registrarte') && !l.startsWith('Sign up')
                && !l.toLowerCase().includes('log in') && !l.toLowerCase().includes('create account')
                && !l.match(/^[0-9 ,.kbmil]+$/) && !result.page_name) {
                result.page_name = l;
                break;
            }
        }

        const infoLinks = document.querySelectorAll('a, span, div');
        for (const el of infoLinks) {
            if (el.textContent.trim() === 'Información' || el.textContent.trim() === 'About' || el.textContent.trim() === 'Info') {
                el.click();
                break;
            }
        }

        return result;
    }""")

    sleep_gaussian(mean=2.5, std=1.0, min_val=1.0)

    more = page.evaluate("""() => {
        const body = document.body.innerText;
        const result = {};
        const lines = body.split('\\n').map(l => l.trim()).filter(l => l);

        for (let i = 0; i < lines.length; i++) {
            const l = lines[i];
            if (l.includes('@') && l.includes('.')) result.email = l;
            if (l.match(/^\\+?[\\d\\s\\-()]{7,}$/)) result.phone = l;
            if (l.toLowerCase().includes('dirección') || l.toLowerCase().includes('address'))
                if (i + 1 < lines.length) result.address = lines[i + 1];
            if (l.toLowerCase().includes('horario') || l.toLowerCase().includes('hours'))
                if (i + 1 < lines.length) result.hours = lines[i + 1];
        }
        return result;
    }""")

    data.update(more)

    pn = _normalize_page_name(data.get("page_name") or "")
    if pn in LOGIN_PAGE_NAMES or not pn:
        data["page_name"] = hint_name

    return data


def _has_login_dialog(page) -> bool:
    try:
        return page.evaluate("""() => {
            const dialogs = document.querySelectorAll('[role="dialog"], [aria-modal="true"]');
            const text = document.body.innerText.toLowerCase();
            for (const d of dialogs) {
                const t = (d.textContent || '').toLowerCase();
                if (t.includes('iniciar sesión') || t.includes('log in') || t.includes('log in to continue')
                    || t.includes('crear cuenta') || t.includes('create account')
                    || t.includes('explora lo que') || t.includes('registrarte')
                    || t.includes('sign up') || t.includes('register')) {
                    return true;
                }
            }
            if (text.includes('registrarte') && text.includes('iniciar sesión')) return true;
            if (text.includes('log in to continue') || text.includes('sign up to see')) return true;
            return false;
        }""")
    except Exception:
        return False


def _dismiss_overlays(page) -> None:
    """Cierra hamburger menu, tooltips, o cualquier overlay que bloquee scroll."""
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)
        except Exception:
            pass
    try:
        page.evaluate("""() => {
            const menus = document.querySelectorAll('[role="menu"], [role="dialog"], [aria-modal="true"]');
            menus.forEach(m => { m.style.display = 'none'; m.remove(); });
            document.body.style.overflow = 'auto';
            return true;
        }""")
    except Exception:
        pass
    sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)


def _click_see_more(page, quick: bool = False) -> bool:
    """Busca y clickea el botón 'Ver más' al final de los resultados.
    Si quick=True, omite pre-scrolls (el caller ya scrolleó).
    Retorna True si lo encontró y clickeó, False si no hay más páginas."""
    try:
        if not quick:
            for _ in range(3):
                page.mouse.wheel(0, 2000)
                time.sleep(0.5)
            time.sleep(1.5)

        btn = page.locator(
            'button:has-text("Ver más"),'
            'button:has-text("See more"),'
            'a:has-text("Ver más"),'
            'span:has-text("Ver más"),'
            '[role="button"]:has-text("Ver más")'
        ).first
        timeout = 2000 if quick else 5000
        if btn.is_visible(timeout=timeout):
            btn.click()
            logger.info("Clicked 'Ver más' button")
            time.sleep(1.5 if quick else 3)
            return True
    except Exception as e:
        logger.debug("_click_see_more: %s", e)

    logger.info("No 'Ver más' button found — end of results")
    return False


def _dismiss_login_modal(page) -> bool:
    for _ in range(3):
        has = _has_login_dialog(page)
        if not has:
            return True
        strategies = [
            lambda: page.keyboard.press("Escape"),
            lambda: page.keyboard.press("Escape"),
            lambda: page.evaluate("document.querySelector('[role=\"dialog\"]')?.querySelector('[aria-label=\"Cerrar\"], [aria-label=\"Close\"]')?.click()"),
            lambda: page.evaluate("document.querySelector('[role=\"dialog\"]')?.querySelector('[aria-label=\"Cerrar ahora\"], [aria-label*=\"close\" i]')?.click()"),
            lambda: page.evaluate("""
                const btns = document.querySelectorAll('button, a, [role="button"]');
                for (const b of btns) {
                    const t = (b.textContent || '').trim().toLowerCase();
                    if ((t === 'x' || t === '\\u00d7' || t.includes('close') || t.includes('cerrar') || t.includes('not now') || t.includes('ahora no')) && b.offsetParent !== null) {
                        b.click(); return true;
                    }
                }
                return false;
            """),
            lambda: page.evaluate("document.body.click()"),
            lambda: page.evaluate("document.querySelectorAll('[role=\"dialog\"], [aria-modal=\"true\"]').forEach(d => d.remove()); document.body.style.overflow = 'auto';"),
        ]
        for i, strat in enumerate(strategies):
            try:
                strat()
                sleep_gaussian(mean=0.8, std=0.3, min_val=0.3)
            except Exception:
                continue
            if not _has_login_dialog(page):
                logger.debug("Modal dismissed via strategy %d", i)
                sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)
                break
        else:
            sleep_gaussian(mean=1.0, std=0.5, min_val=0.5)
    return not _has_login_dialog(page)


def _find_profile_url(page, page_name: str) -> tuple[str, str]:
    try:
        result = page.evaluate("""(name) => {
            const target = name.toLowerCase().trim();
            const links = document.querySelectorAll('a');
            let fbUrl = '';
            let igUrl = '';

            for (const link of links) {
                const txt = (link.textContent || '').trim().toLowerCase();
                const href = (link.href || '').toLowerCase();

                if (!txt.includes(target) && !href.includes(target.replace(/[^a-z0-9]/g, ''))) continue;
                if (!link.offsetParent) continue;

                // Extract real URL from Facebook redirect (l.php)
                let realHref = href;
                if (href.includes('l.facebook.com/l.php')) {
                    const uMatch = href.match(/[?&]u=([^&]+)/);
                    if (uMatch) realHref = decodeURIComponent(uMatch[1]);
                }

                if (realHref.includes('instagram.com') || realHref.includes('instagr.am')) {
                    igUrl = realHref.replace(/\\/_u\\//, '/');
                    if (!igUrl.startsWith('http')) igUrl = 'https://' + igUrl;
                }
                if (realHref.includes('facebook.com') && !realHref.includes('/ads/') && !realHref.includes('/login/')
                    && !realHref.includes('/sharer/') && !realHref.includes('l.facebook.com')) {
                    const path = realHref.replace('https://www.facebook.com/', '').split('?')[0].split('/')[0];
                    if (path && path.length > 2 && !path.includes('.')) {
                        fbUrl = 'https://www.facebook.com/' + path;
                    }
                }
            }
            return { fbUrl: fbUrl, igUrl: igUrl };
        }""", page_name)
        return (result.get("fbUrl", "") or "", result.get("igUrl", "") or "")
    except Exception:
        return ("", "")


def _click_profile_link(page, page_name: str, search_url: str, query: str = "") -> bool:
    try:
        page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
        sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)
        _select_all_ads(page)
        _dismiss_login_modal(page)

        # Re-submit the search to get fresh results
        if query:
            for label in ["Search by keyword or", "Buscar por palabra clave o", "Search by", "Buscar"]:
                try:
                    box = page.get_by_role("searchbox", name=label)
                    box.first.click(timeout=3000)
                    box.first.fill(query)
                    box.first.press("Enter")
                    logger.info("Re-submitted search for: %s", query)
                    sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)
                    break
                except Exception:
                    continue
            else:
                page.keyboard.press("Enter")
                sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)

        _wait_for_results(page, timeout=15)
        sleep_gaussian(mean=1.5, std=0.5, min_val=0.8)
        clicked = page.evaluate("""(pageName) => {
            const links = document.querySelectorAll('a');
            const target = pageName.toLowerCase().trim();
            for (const link of links) {
                const txt = (link.textContent || '').trim().toLowerCase();
                if (txt === target || (txt.includes(target) && txt.length < target.length + 30)) {
                    if (link.href && link.href.includes('facebook.com') &&
                        !link.href.includes('/ads/') && !link.href.includes('/login/') && !link.href.includes('/checkpoint/')) {
                        link.scrollIntoView({ behavior: 'instant', block: 'center' });
                        link.click();
                        return true;
                    }
                }
            }
            return false;
        }""", page_name)
        if clicked:
            logger.info("Clicked profile link for '%s' from ads library", page_name)
            sleep_gaussian(mean=3.0, std=1.0, min_val=1.5)
        return clicked
    except Exception:
        return False


def run_profile(
    page,
    page_id: str,
    output_dir: str,
    attempt: int = 0,
    hint_url: str = "",
    hint_name: str = "",
    ads_count: int | None = None,
) -> int:
    display_name = hint_name or page_id
    profile_url = hint_url

    if not profile_url or "://" not in profile_url:
        logger.warning("No valid profile URL for '%s'", display_name)
        return 0

    try:
        page.goto(profile_url, wait_until="domcontentloaded", timeout=20000,
                  referer="https://www.facebook.com/ads/library/")
        sleep_gaussian(mean=4.0, std=1.0, min_val=2.0)
    except Exception as e:
        logger.warning("Profile goto timed out for '%s': %s", display_name, str(e)[:60])
        return 0

    is_instagram = "instagram.com" in profile_url or "instagr.am" in profile_url

    try:
        if not _handle_challenge(page):
            logger.warning("Challenge could not be resolved for profile '%s'", display_name)
            return 0

        # Try dismissing modals multiple times
        for _ in range(3):
            if _dismiss_login_modal(page):
                sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)
                break
            sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)

        sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)

        # Try extracting data even if login page/modal is present (data may be underneath)
        _dismiss_login_modal(page)
        sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)

        if is_instagram:
            dom_data = _extract_profile_from_instagram(page, hint_name or display_name)
        else:
            dom_data = _extract_profile_from_dom(page, display_name, hint_name)

        if not dom_data or not dom_data.get("page_name"):
            if _is_login_page(page):
                logger.warning("Profile '%s' redirected to login, no data extracted", display_name)
            else:
                logger.info("Could not extract any profile data for %s (no page_name)", display_name)
            return 0

        if _is_private_page(page):
            logger.warning("Private or unavailable page for %s, skipping", display_name)
            return 0

        if not dom_data.get("page_name"):
            logger.info("Could not extract any profile data for %s (no page_name)", display_name)
            return 0

        payload_hash = hash_payload(dom_data)
        pn = hint_name or display_name

        model = FacebookProfileModel(
            page_id=page_id,
            page_name=pn,
            page_url=profile_url,
            phone=dom_data.get("phone"),
            website_url=dom_data.get("website_url"),
            bio=dom_data.get("bio"),
            category=dom_data.get("category"),
            email=dom_data.get("email"),
            address=dom_data.get("address"),
            hours=dom_data.get("hours"),
            followers_count=dom_data.get("followers_count"),
            likes_count=dom_data.get("likes_count"),
            ads_count=ads_count,
            payload_hash=payload_hash,
            raw_payload=dom_data,
        )

        path = export_profile(model, output_dir)
        logger.info("Exported profile %s -> %s", display_name, path)
        return 1

    except KillSwitchError:
        raise
    except Exception as e:
        logger.error("Profile %s failed (attempt %d): %s", display_name, attempt, e)
        raise


def run_scraper_sync(
    query: str,
    output_dir: str,
    country: str = "MX",
    ad_type: str = "all",
    use_graph_api_for_ads: bool = False,
    max_pages: int = 50,
    exclude_page_ids: list[str] | None = None,
    camoufox=None,
    browser=None,
    context=None,
    page=None,
) -> dict:
    logger.info("Starting scraper for query: %s -> %s", query, output_dir)

    proxy_rotator = ProxyRotator(
        proxies=([settings.proxy_url] if settings.proxy_url else []),
        sticky_seconds=settings.proxy_sticky_seconds,
    )

    owns_browser = camoufox is None
    if owns_browser:
        camoufox, browser, context, page = create_browser()
        warmup_session(page)
    else:
        logger.debug("Reusing browser from pool")

    collected_pages: dict[str, dict] = {}
    total_ads = 0
    total_profiles = 0

    try:
        if use_graph_api_for_ads:
            # ── PHASE 1 (Graph API): ads_archive ──────────────────
            logger.info("Phase 1: using Graph API ads_archive for query '%s'", query)
            pages = graph_search_ads(query, country=country, ad_type=ad_type, max_pages=max_pages)
            for p in pages:
                pid = p.get("page_id") or _normalize_page_name(p.get("page_name", ""))
                if pid and pid not in collected_pages:
                    collected_pages[pid] = p
            total_ads = len(pages)
            logger.info("Graph API ads search complete: %d pages collected", len(collected_pages))

            login_to_facebook(page)
            sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)
        else:
            # ── LOGIN (single session) ─────────────────────────────
            login_to_facebook(page)
            sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)

            # ── PHASE 1 (browser): ADS ────────────────────────────
            attempt = 0
            max_attempts = 3
            success = False

            while attempt < max_attempts and not success:
                try:
                    proxy_rotator.acquire()
                    total_ads, total_available = run_query(page, query, output_dir, collected_pages, attempt, country, ad_type)
                    coverage = f"/{total_available}" if total_available else ""
                    logger.info("Query '%s' complete: %d%s ads found, %d unique pages",
                                query, total_ads, coverage, len(collected_pages))
                    success = True
                except KillSwitchError:
                    logger.warning("Kill-switch: rotating proxy for query '%s'", query)
                    proxy_rotator.mark_compromised()
                    attempt += 1
                    backoff = should_backoff(attempt)
                    logger.info("Backoff %.1fs before retry", backoff)
                    time.sleep(backoff)

            if not success:
                logger.error("Query '%s' failed after %d attempts", query, max_attempts)

        # ── PHASE 2: PROFILES ─────────────────────────────────────
        logger.info("Phase 2: scraping %d unique page profiles", len(collected_pages))

        scraped_cache = load_cache()
        exclude_set = set(str(x) for x in (exclude_page_ids or []))
        skipped_cache = 0
        skipped_excluded = 0

        for key, pinfo in list(collected_pages.items()):
            hint_name = pinfo.get("page_name", "")
            platforms = pinfo.get("platforms", ["Facebook"])

            if not hint_name:
                continue

            page_id = str(pinfo.get("page_id", ""))
            if is_cached(page_id):
                skipped_cache += 1
                continue
            if page_id in exclude_set:
                skipped_excluded += 1
                continue

            p_clean = [p.lower().strip() for p in platforms]
            if not any("facebook" in p or "fb" in p for p in p_clean):
                logger.info("Skipping Instagram-only profile '%s': platforms=%s", hint_name, platforms)
                continue

            fb_url, ig_url = _find_profile_url(page, hint_name)
            profile_url = fb_url or ""
            if ig_url and not profile_url:
                continue
            if not profile_url:
                if page_id:
                    profile_url = f"https://www.facebook.com/{page_id}"
                    logger.info("No ad-library link for '%s', trying page_id URL: %s", hint_name, profile_url)
                else:
                    logger.warning("No Facebook URL found for '%s', skipping", hint_name)
                    continue

            logger.info("Opening tab for '%s': %s", hint_name, profile_url)

            for attempt in range(2):
                try:
                    proxy_rotator.acquire()
                    tab = context.new_page()
                    try:
                        profiles = run_profile(
                            tab, hint_name, output_dir,
                            attempt=attempt, hint_url=profile_url, hint_name=hint_name,
                            ads_count=pinfo.get("ads_count", 0),
                        )
                        if profiles > 0 and page_id:
                            add_to_cache(page_id)
                        logger.info("Profile '%s' complete: %d records", hint_name, profiles)
                        total_profiles += profiles
                    finally:
                        try:
                            tab.close()
                        except Exception:
                            pass
                    break
                except KillSwitchError:
                    logger.warning("Kill-switch: rotating proxy for profile %s", hint_name)
                    proxy_rotator.mark_compromised()
                    backoff = should_backoff(attempt)
                    logger.info("Backoff %.1fs before retry", backoff)
                    time.sleep(backoff)
                except Exception as e:
                    logger.error("Profile '%s' failed (attempt %d): %s", hint_name, attempt, e)
                    break

        if skipped_cache or skipped_excluded:
            logger.info("Phase 2 skipped: %d cached, %d excluded (page_ids)", skipped_cache, skipped_excluded)

    finally:
        if owns_browser and not settings.camoufox_headless:
            logger.info("Non-headless: browser stays open. Press Ctrl+C to close.")
            try:
                while True:
                    page.wait_for_timeout(5000)
            except KeyboardInterrupt:
                pass
            browser.close()
            camoufox._playwright.stop()
        elif owns_browser:
            browser.close()
            camoufox._playwright.stop()

    logger.info("Scraper finished: %d ads, %d profiles", total_ads, total_profiles)

    unique_pages = len(collected_pages)
    skipped_pages = total_ads - unique_pages if total_ads >= unique_pages else 0

    return {
        "query": query,
        "ads_count": total_ads,
        "unique_pages": unique_pages,
        "skipped_duplicate_pages": skipped_pages,
        "profiles_count": total_profiles,
    }


def run_with_pool(
    query: str,
    output_dir: str,
    country: str = "ALL",
    ad_type: str = "all",
    use_graph_api_for_ads: bool = False,
    max_pages: int = 50,
    exclude_page_ids: list[str] | None = None,
) -> dict:
    from src.browser.manager import get_pool

    pool = get_pool()
    inst = pool.acquire()
    try:
        return run_scraper_sync(
            query, output_dir, country=country, ad_type=ad_type,
            use_graph_api_for_ads=use_graph_api_for_ads,
            max_pages=max_pages,
            exclude_page_ids=exclude_page_ids or [],
            camoufox=inst.camoufox, browser=inst.browser,
            context=inst.context, page=inst.page,
        )
    finally:
        pool.release(inst)


def main_cli():
    parser = argparse.ArgumentParser(
        description="Facebook Ads Scraper & Profile Extractor (CLI mode)"
    )
    parser.add_argument("--queries", nargs="+", required=True, help="Search queries")
    parser.add_argument("--output-dir", default=settings.output_dir, help="Output directory")
    parser.add_argument("--proxy-list", nargs="*", default=[], help="Proxy URLs (optional)")
    args = parser.parse_args()

    queries = args.queries[: settings.max_queries_per_session]

    for query in queries:
        logger.info("CLI: processing query '%s'", query)
        result = run_scraper_sync(query, args.output_dir)
        logger.info("CLI: %s", result)

    return 0


if __name__ == "__main__":
    sys.exit(main_cli())
