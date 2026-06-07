import logging

from typing import Any, Optional

logger = logging.getLogger(__name__)


def parse_ad_card(raw: dict) -> Optional[dict]:
    try:
        raw = raw.get("data", raw)
    except AttributeError:
        return None

    paths = [
        ["adCard", "collateral", "snapshot"],
        ["adCard", "snapshot"],
        ["collateral", "snapshot"],
        ["snapshot"],
        ["adCard"],
    ]

    snapshot = None
    for p in paths:
        cursor = raw
        for key in p:
            cursor = cursor.get(key) if isinstance(cursor, dict) else None
            if cursor is None:
                break
        if isinstance(cursor, dict):
            snapshot = cursor
            break

    if not snapshot:
        snapshot = raw

    ad_id = snapshot.get("adArchiveID") or snapshot.get("adArchiveId") or snapshot.get("id")
    if not ad_id:
        return None

    return {
        "ad_archive_id": ad_id,
        "page_id": snapshot.get("pageID") or snapshot.get("page_id"),
        "page_name": snapshot.get("pageName") or snapshot.get("page_name"),
        "media_cdn_urls": [
            {
                "url": m.get("uri"),
                "width": m.get("width"),
                "height": m.get("height"),
                "mime_type": m.get("mimeType"),
            }
            for m in (snapshot.get("mediaCDNURLs") or [])
        ],
        "link_url": snapshot.get("linkURL"),
        "body": snapshot.get("body", {}).get("text") if isinstance(snapshot.get("body"), dict) else snapshot.get("body") or None,
        "cta_text": snapshot.get("ctaText"),
        "advertiser": snapshot.get("advertiser"),
        "started_at": snapshot.get("startedAt"),
        "ended_at": snapshot.get("endedAt"),
        "languages": snapshot.get("languages") or [],
        "regions": snapshot.get("regions") or [],
        "impressions_min": snapshot.get("impressions", {}).get("min"),
        "impressions_max": snapshot.get("impressions", {}).get("max"),
        "spend_min": snapshot.get("spend", {}).get("min"),
        "spend_max": snapshot.get("spend", {}).get("max"),
    }


def parse_graphql_batch(raw: dict) -> list[dict]:
    results = []
    edges = raw.get("data", {}).get("viewer", {}).get("ad_library_search", {}).get("search_results", {}).get("edges", [])
    for edge in edges:
        node = edge.get("node", {})
        card = parse_ad_card(node)
        if card:
            results.append(card)
    return results
