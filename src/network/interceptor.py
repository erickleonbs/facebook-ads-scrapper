import json
import logging

logger = logging.getLogger(__name__)


TARGET_ENDPOINTS = {
    "/ads/library/async/search_ads/",
    "/api/graphql/",
    "profile_tile_sections",
    "about_profile_tiles",
}


class ResponseIntercepted(Exception):
    pass
