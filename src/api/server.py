import logging
import os

from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from src.config import settings
from src.api.auth import verify_token
from src.api.schemas import ScrapeRequest, JobResponse, HealthResponse
from src.api.job_manager import create_and_run_job, get_job_status, can_accept_job, cleanup_job_dir
from src.browser.manager import reset_pool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("api")

app = FastAPI(
    title="Facebook Ads Scraper API",
    version="0.1.0",
    description="Scrape Facebook Ads Library and extract public profile metadata",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS_DIR = os.path.join(settings.output_dir, "jobs")


@app.on_event("startup")
async def startup():
    os.makedirs(JOBS_DIR, exist_ok=True)
    logger.info("API started on port %d with %d token(s), pool size %d",
                settings.api_port, len(settings.api_tokens), settings.browser_pool_size)


@app.on_event("shutdown")
async def shutdown():
    reset_pool()
    logger.info("API shutdown complete")


@app.get("/v1/health", response_model=HealthResponse)
async def health():
    return HealthResponse()


@app.post("/v1/scrape", status_code=status.HTTP_202_ACCEPTED)
async def start_scrape(
    request: ScrapeRequest,
    token: str = Depends(verify_token),
):
    if not await can_accept_job():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Max concurrent jobs reached ({settings.browser_pool_size}). Try again later.",
        )

    use_graph = request.use_graph_api_for_ads or settings.use_graph_api_for_ads
    max_pages = request.max_pages or settings.max_pages_to_collect
    exclude_ids = request.exclude_page_ids or []

    job_id = await create_and_run_job(
        request.query, JOBS_DIR,
        country=request.country,
        ad_type=request.ad_type,
        use_graph_api_for_ads=use_graph,
        max_pages=max_pages,
        exclude_page_ids=exclude_ids,
    )

    return {
        "job_id": job_id,
        "status": "processing",
        "query": request.query,
        "country": request.country,
        "ad_type": request.ad_type,
        "use_graph_api_for_ads": use_graph,
        "max_pages": max_pages,
    }


@app.get("/v1/jobs/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: str,
    background_tasks: BackgroundTasks,
    token: str = Depends(verify_token),
):
    result = get_job_status(job_id, JOBS_DIR)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if result.get("status") == "completed":
        job_dir = os.path.join(JOBS_DIR, job_id)
        background_tasks.add_task(cleanup_job_dir, job_dir)

    return JobResponse(**result)
