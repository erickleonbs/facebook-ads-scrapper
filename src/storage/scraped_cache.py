import json
import logging
import os

from src.config import settings

logger = logging.getLogger(__name__)


def load_cache() -> set[str]:
    path = settings.scraped_cache_file
    if not os.path.exists(path):
        return set()
    try:
        with open(path, "r") as f:
            data = json.load(f)
        if isinstance(data, list):
            return set(data)
        logger.warning("scraped_cache has unexpected format, resetting")
        return set()
    except Exception as e:
        logger.warning("Failed to load scraped cache: %s", e)
        return set()


def save_cache(page_ids: set[str]) -> None:
    path = settings.scraped_cache_file
    try:
        with open(path, "w") as f:
            json.dump(sorted(page_ids), f, indent=2)
    except Exception as e:
        logger.warning("Failed to save scraped cache: %s", e)


def add_to_cache(page_id: str) -> None:
    cache = load_cache()
    cache.add(str(page_id))
    save_cache(cache)


def is_cached(page_id: str) -> bool:
    return str(page_id) in load_cache()
