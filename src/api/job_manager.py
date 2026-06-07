import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone

import redis as redis_lib

from src.config import settings
from src.main import run_with_pool

logger = logging.getLogger(__name__)

MAX_CONCURRENT_JOBS = settings.browser_pool_size
_active_jobs = 0
_lock = asyncio.Lock()


async def can_accept_job() -> bool:
    global _active_jobs
    async with _lock:
        return _active_jobs < MAX_CONCURRENT_JOBS


async def _increment_jobs() -> None:
    global _active_jobs
    async with _lock:
        _active_jobs += 1


async def _decrement_jobs() -> None:
    global _active_jobs
    async with _lock:
        _active_jobs = max(0, _active_jobs - 1)


def create_job_data_dir(jobs_dir: str, job_id: str) -> str:
    path = os.path.join(jobs_dir, job_id)
    os.makedirs(path, exist_ok=True)
    return path


def write_job_file(job_dir: str, data: dict) -> None:
    path = os.path.join(job_dir, "job.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)


def read_job_file(job_dir: str) -> dict | None:
    path = os.path.join(job_dir, "job.json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


EXCLUDE_PAGE_KEYWORDS = [
    "gob.mx", "gobierno", "politica", "diputad", "senador", "partido",
    "noticia", "periodico", "news", "diario", "el norte", "milenio",
    "universal", "excelsior", "reforma", "jornada", "debate",
]

def _is_relevant_ad(ad: dict) -> bool:
    page_name = (ad.get("page_name") or "").lower()
    body = (ad.get("body") or "").lower()
    combined = f"{page_name} {body}"
    for kw in EXCLUDE_PAGE_KEYWORDS:
        if kw in combined:
            return False
    return True


def read_result_files(job_dir: str) -> tuple[list[dict], list[dict]]:
    ads = []
    profiles = []

    if not os.path.isdir(job_dir):
        return ads, profiles

    for fname in sorted(os.listdir(job_dir)):
        if not fname.endswith(".json") or fname == "job.json":
            continue
        fpath = os.path.join(job_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if fname.startswith("profile_"):
                profiles.append(data)
            elif _is_relevant_ad(data):
                ads.append(data)
        except Exception as e:
            logger.warning("Failed to read result file %s: %s", fpath, e)

    return ads, profiles


async def create_and_run_job(
    query: str,
    jobs_dir: str,
    country: str = "ALL",
    ad_type: str = "all",
    use_graph_api_for_ads: bool = False,
    max_pages: int = 50,
    exclude_page_ids: list[str] | None = None,
) -> str:
    job_id = str(uuid.uuid4())
    job_dir = create_job_data_dir(jobs_dir, job_id)
    created_at = datetime.now(timezone.utc).isoformat()

    initial = {
        "job_id": job_id,
        "query": query,
        "status": "processing",
        "ads_count": 0,
        "profiles_count": 0,
        "error": None,
        "created_at": created_at,
        "completed_at": None,
    }
    write_job_file(job_dir, initial)

    await _increment_jobs()
    asyncio.create_task(
        _execute_job(
            job_id, query, job_dir, country, ad_type,
            use_graph_api_for_ads, max_pages, exclude_page_ids or [],
        )
    )

    return job_id


async def _execute_job(
    job_id: str,
    query: str,
    job_dir: str,
    country: str = "ALL",
    ad_type: str = "all",
    use_graph_api_for_ads: bool = False,
    max_pages: int = 50,
    exclude_page_ids: list[str] | None = None,
) -> None:
    try:
        result = await asyncio.to_thread(
            run_with_pool, query, job_dir, country, ad_type,
            use_graph_api_for_ads, max_pages, exclude_page_ids or [],
        )

        ads, profiles = read_result_files(job_dir)

        completed = {
            "job_id": job_id,
            "query": query,
            "status": "completed",
            "ads_count": len(ads),
            "profiles_count": len(profiles),
            "ads": ads,
            "profiles": profiles,
            "error": None,
            "created_at": read_job_file(job_dir).get("created_at") if read_job_file(job_dir) else "",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        write_job_file(job_dir, completed)
        _publish_job_complete(job_id, completed)
        logger.info("Job %s completed: %d ads, %d profiles", job_id, len(ads), len(profiles))

    except Exception as e:
        logger.error("Job %s failed: %s", job_id, e)
        current = read_job_file(job_dir) or {}
        failed = {
            **current,
            "status": "failed",
            "error": str(e),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        write_job_file(job_dir, failed)

    finally:
        await _decrement_jobs()


def _publish_job_complete(job_id: str, data: dict) -> None:
    try:
        r = redis_lib.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            decode_responses=True,
        )
        channel = f"job:complete:{job_id}"
        payload = json.dumps(data)
        r.publish(channel, payload)
        r.setex(f"job:result:{job_id}", 3600, payload)
        logger.info("Published job %s result to Redis", job_id)
    except Exception as e:
        logger.warning("Redis publish failed (non-critical): %s", e)


def cleanup_job_dir(job_dir: str) -> None:
    import shutil
    try:
        if os.path.isdir(job_dir):
            shutil.rmtree(job_dir)
            logger.info("Cleaned up job directory: %s", job_dir)
    except Exception as e:
        logger.warning("Failed to clean up job %s: %s", job_dir, e)


def get_job_status(job_id: str, jobs_dir: str) -> dict | None:
    job_dir = os.path.join(jobs_dir, job_id)
    data = read_job_file(job_dir)
    if data is None:
        return None

    ads, profiles = read_result_files(job_dir)

    return {
        "job_id": data.get("job_id", job_id),
        "query": data.get("query", ""),
        "status": data.get("status", "unknown"),
        "ads_count": len(ads),
        "profiles_count": len(profiles),
        "ads": ads,
        "profiles": profiles,
        "error": data.get("error"),
        "created_at": data.get("created_at", ""),
        "completed_at": data.get("completed_at"),
    }
