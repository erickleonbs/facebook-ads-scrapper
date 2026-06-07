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
PAGE_ID_RE = re.compile(r'"pageID"\s*:\s*"(\d+)"')
PAGE_NAME_RE = re.compile(r'"pageName"\s*:\s*"([^"]+)"')
PHONE_RE = re.compile(r'"phone"\s*:\s*"([^"]+)"')
WEBSITE_RE = re.compile(r'"websiteUrl"\s*:\s*"([^"]+)"')
BIO_RE = re.compile(r'"bio"\s*:\s*"([^"]+)"')
CATEGORY_RE = re.compile(r'"category"\s*:\s*"([^"]+)"')
EMAIL_RE = re.compile(r'"email"\s*:\s*"([^"]+)"')


def extract_profile_from_html(html: str) -> Optional[dict]:
    payload = _extract_payload_json(html)
    if payload:
        return payload

    result = {}

    page_id_match = PAGE_ID_RE.search(html)
    if page_id_match:
        result["page_id"] = page_id_match.group(1)

    page_name_match = PAGE_NAME_RE.search(html)
    if page_name_match:
        result["page_name"] = page_name_match.group(1)

    phone_match = PHONE_RE.search(html)
    if phone_match:
        result["phone"] = phone_match.group(1)

    website_match = WEBSITE_RE.search(html)
    if website_match:
        result["website_url"] = website_match.group(1)

    bio_match = BIO_RE.search(html)
    if bio_match:
        result["bio"] = bio_match.group(1)

    category_match = CATEGORY_RE.search(html)
    if category_match:
        result["category"] = category_match.group(1)

    email_match = EMAIL_RE.search(html)
    if email_match:
        result["email"] = email_match.group(1)

    if not result:
        return None

    return result


def _extract_payload_json(html: str) -> Optional[dict]:
    match = PAYLOAD_RE.search(html)
    if match:
        try:
            raw = json.loads(match.group(1))
            return _normalize_payload(raw)
        except json.JSONDecodeError as e:
            logger.debug("Failed to parse __payload: %s", e)

    for script_match in JSON_SCRIPT_RE.finditer(html):
        try:
            raw = json.loads(script_match.group(1).strip())
            if isinstance(raw, dict):
                normalized = _normalize_payload(raw)
                if normalized:
                    return normalized
        except json.JSONDecodeError:
            continue

    return None


def _normalize_payload(raw: dict) -> Optional[dict]:
    if "page" not in raw and "pageID" not in str(raw):
        return None

    page = raw.get("page", raw)
    result = {}

    result["page_id"] = (
        page.get("id")
        or page.get("pageID")
        or page.get("page_id")
        or raw.get("pageID")
    )

    if not result["page_id"]:
        return None

    result["page_name"] = page.get("name") or page.get("pageName") or page.get("page_name")

    phone = (
        page.get("phone")
        or page.get("Phone")
        or page.get("contact_info", {}).get("phone")
    )
    if phone:
        result["phone"] = str(phone).strip()

    website = (
        page.get("websiteUrl")
        or page.get("website")
        or page.get("Website")
        or page.get("website_url")
        or page.get("externalUrl")
        or page.get("contact_info", {}).get("website")
    )
    if website:
        result["website_url"] = str(website).strip()

    bio = (
        page.get("bio")
        or page.get("description")
        or page.get("aboutText")
        or page.get("pageDescription")
        or page.get("about")
    )
    if bio:
        result["bio"] = str(bio).strip()

    category = (
        page.get("category")
        or page.get("categoryType")
        or page.get("categoryName")
        or page.get("category_name")
    )
    if category:
        result["category"] = str(category).strip()

    email_addr = (
        page.get("email")
        or page.get("Email")
        or page.get("contact_info", {}).get("email")
    )
    if email_addr:
        result["email"] = str(email_addr).strip()

    return result
