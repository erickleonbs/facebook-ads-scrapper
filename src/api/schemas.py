from pydantic import BaseModel, Field
from typing import Any, Optional
from datetime import datetime


class ScrapeRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Search query for Ads Library")
    country: str = Field("ALL", min_length=2, max_length=2, description="Country code (ISO 3166-1 alpha-2), e.g. MX, US, ALL")
    ad_type: str = Field("all", description="Ad type filter: 'all' or 'political_and_issue_ads'")
    use_graph_api_for_ads: bool = Field(False, description="Use Graph API ads_archive instead of browser for Phase 1")
    max_pages: int = Field(50, ge=1, le=500, description="Max unique pages to collect when using Graph API for ads")
    exclude_page_ids: list[str] = Field(default_factory=list, description="Page IDs to skip (already scraped in previous jobs)")


class JobResponse(BaseModel):
    job_id: str
    query: str
    status: str
    ads_count: int = 0
    profiles_count: int = 0
    ads: list[dict[str, Any]] = Field(default_factory=list)
    profiles: list[dict[str, Any]] = Field(default_factory=list)
    error: Optional[str] = None
    created_at: str = ""
    completed_at: Optional[str] = None


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"
