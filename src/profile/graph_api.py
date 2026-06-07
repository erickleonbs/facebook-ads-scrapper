import logging

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

GRAPH_API_BASE = "https://graph.facebook.com/v22.0"

FIELDS = ",".join([
    "about",
    "description",
    "website",
    "phone",
    "emails",
    "general_info",
    "category",
    "link",
    "username",
    "global_brand_page_name",
    "page_about_description",
    "followers_count",
    "name",
])


def fetch_profile(page_id: str) -> dict | None:
    token = settings.fb_access_token
    if not token:
        logger.debug("Graph API: no FB_APP_ID/FB_APP_SECRET configured")
        return None

    url = f"{GRAPH_API_BASE}/{page_id}"
    params = {"fields": FIELDS, "access_token": token}

    try:
        resp = httpx.get(url, params=params, timeout=10)
    except httpx.RequestError as e:
        logger.warning("Graph API request failed for %s: %s", page_id, e)
        return None

    if resp.status_code == 200:
        data = resp.json()
        return _map_profile(data)

    logger.debug("Graph API returned %d for %s: %s", resp.status_code, page_id, resp.text[:200])
    return None


def _map_profile(data: dict) -> dict:
    return {
        "page_name": data.get("name") or data.get("global_brand_page_name") or data.get("username"),
        "bio": data.get("description") or data.get("about") or data.get("page_about_description") or data.get("general_info"),
        "website_url": data.get("website"),
        "phone": data.get("phone"),
        "email": data.get("emails", [None])[0] if isinstance(data.get("emails"), list) else data.get("emails"),
        "category": data.get("category"),
        "followers_count": data.get("followers_count"),
        "profile_picture_url": None,
        "cover_photo_url": None,
        "likes_count": None,
        "address": None,
        "hours": None,
        "raw_graphql": data,
    }
