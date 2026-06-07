import logging
from typing import Optional

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

ADS_ARCHIVE_FIELDS = ",".join([
    "page_id",
    "page_name",
    "ad_archive_id",
    "ad_snapshot_url",
    "ad_delivery_start_time",
    "ad_delivery_stop_time",
])


def search_ads(
    query: str,
    country: str = "ALL",
    ad_type: str = "all",
    max_pages: int = 50,
) -> list[dict]:
    token = settings.fb_access_token
    if not token:
        logger.error("Graph API ads search requires FB_ACCESS_TOKEN or FB_APP_ID + FB_APP_SECRET")
        return []

    api_version = settings.fb_graph_api_version
    base = f"https://graph.facebook.com/{api_version}/ads_archive"

    search_terms = query
    ad_reached_countries = f'["{country}"]' if country and country != "ALL" else "[]"
    ad_type_param = "ALL" if ad_type == "all" else "POLITICAL_AND_ISSUE_ADS"

    collected_pages: dict[str, dict] = {}
    after: Optional[str] = None
    request_count = 0
    max_requests = 50

    while len(collected_pages) < max_pages and request_count < max_requests:
        params = {
            "search_terms": search_terms,
            "ad_type": ad_type_param,
            "ad_reached_countries": ad_reached_countries,
            "limit": 100,
            "fields": ADS_ARCHIVE_FIELDS,
            "access_token": token,
        }
        if after:
            params["after"] = after

        try:
            resp = httpx.get(base, params=params, timeout=30)
        except httpx.RequestError as e:
            logger.warning("Graph API request failed: %s", e)
            break

        request_count += 1

        if resp.status_code != 200:
            logger.warning(
                "Graph API returned %d: %s", resp.status_code, resp.text[:300]
            )
            break

        data = resp.json()
        items = data.get("data", [])
        if not items:
            logger.info("No more items from ads_archive, stopping")
            break

        before_count = len(collected_pages)

        for item in items:
            page_id = item.get("page_id")
            page_name = item.get("page_name", "")
            if not page_id:
                continue
            if page_id not in collected_pages:
                collected_pages[page_id] = {
                    "page_id": page_id,
                    "page_name": page_name,
                    "ad_archive_id": item.get("ad_archive_id"),
                    "ad_snapshot_url": item.get("ad_snapshot_url"),
                    "ad_delivery_start_time": item.get("ad_delivery_start_time"),
                    "ad_delivery_stop_time": item.get("ad_delivery_stop_time"),
                    "platforms": ["Facebook"],
                }
                if len(collected_pages) >= max_pages:
                    break

        new_pages = len(collected_pages) - before_count
        logger.info(
            "Ads archive page %d: got %d items, %d new unique pages (total: %d)",
            request_count, len(items), new_pages, len(collected_pages),
        )

        paging = data.get("paging", {})
        cursors = paging.get("cursors", {})
        after = cursors.get("after")
        if not after:
            logger.info("No more paging cursors, stopping")
            break

        next_url = paging.get("next")
        if not next_url:
            logger.info("No next URL in paging, stopping")
            break

    logger.info(
        "Graph API ads search complete: %d unique pages in %d requests",
        len(collected_pages), request_count,
    )

    return list(collected_pages.values())
