import json
import re
import logging

from typing import Optional

logger = logging.getLogger(__name__)


PAYLOAD_RE = re.compile(r'__payload\s*=\s*(\{.+?\});', re.DOTALL)
JSON_SCRIPT_RE = re.compile(
    r'<script[^>]+type=["\']application/json["\'][^>]*>(.*?)</script>',
    re.DOTALL,
)
AD_DATA_RE = re.compile(
    r'<script[^>]*>(.*?)</script>',
    re.DOTALL,
)


def extract_payload_from_html(html: str) -> Optional[dict]:
    match = PAYLOAD_RE.search(html)
    if match:
        try:
            data = json.loads(match.group(1))
            return _normalize_ad_data(data)
        except json.JSONDecodeError as e:
            logger.warning("Failed to parse __payload: %s", e)
            return None

    for script_match in JSON_SCRIPT_RE.finditer(html):
        try:
            data = json.loads(script_match.group(1).strip())
            if isinstance(data, dict):
                normalized = _normalize_ad_data(data)
                if normalized:
                    return normalized
        except json.JSONDecodeError:
            continue

    for script_match in AD_DATA_RE.finditer(html):
        content = script_match.group(1).strip()
        if not content or "ad_archive_id" not in content:
            continue
        try:
            data = json.loads(content)
            if isinstance(data, dict):
                normalized = _normalize_ad_data(data)
                if normalized:
                    return normalized
        except json.JSONDecodeError:
            continue

    return None


def _normalize_ad_data(raw: dict) -> Optional[dict]:
    if "adCard" in raw or "adCard" in str(raw):
        return raw

    conn = (
        raw.get("data", {})
        .get("viewer", {})
        .get("ad_library_search", {})
        .get("search_results_connection", {})
    )
    if conn and conn.get("edges"):
        return raw

    if raw.get("search_results_connection", {}).get("edges"):
        return raw

    return None
