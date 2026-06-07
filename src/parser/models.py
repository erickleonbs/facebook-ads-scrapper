from pydantic import BaseModel, Field
from typing import Optional, Any
from datetime import datetime


class MediaCDN(BaseModel):
    url: str
    width: Optional[int] = None
    height: Optional[int] = None
    mime_type: Optional[str] = None


class AdSnapshot(BaseModel):
    ad_archive_id: str = Field(..., alias="adArchiveID")
    page_id: Optional[str] = Field(None, alias="pageID")
    page_name: Optional[str] = Field(None, alias="pageName")
    media_cdn_urls: list[MediaCDN] = Field(default_factory=list)
    link_url: Optional[str] = Field(None, alias="linkURL")
    body: Optional[str] = None
    cta_text: Optional[str] = Field(None, alias="ctaText")
    advertiser: Optional[str] = None
    started_at: Optional[datetime] = Field(None, alias="startedAt")
    ended_at: Optional[datetime] = Field(None, alias="endedAt")
    languages: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    impressions_min: Optional[int] = Field(None, alias="impressionsMin")
    impressions_max: Optional[int] = Field(None, alias="impressionsMax")
    spend_min: Optional[float] = Field(None, alias="spendMin")
    spend_max: Optional[float] = Field(None, alias="spendMax")

    class Config:
        populate_by_name = True


class FacebookAdModel(BaseModel):
    ad_archive_id: str
    page_id: Optional[str] = None
    page_name: Optional[str] = None
    page_url: Optional[str] = None
    media_cdn_urls: list[MediaCDN] = Field(default_factory=list)
    link_url: Optional[str] = None
    body: Optional[str] = None
    cta_text: Optional[str] = None
    advertiser: Optional[str] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    languages: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    impressions_min: Optional[int] = None
    impressions_max: Optional[int] = None
    spend_min: Optional[float] = None
    spend_max: Optional[float] = None
    snapshot: AdSnapshot = Field(default_factory=lambda: AdSnapshot(ad_archive_id="", page_id=""))
    payload_hash: str = ""
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    scraped_at: datetime = Field(default_factory=datetime.utcnow)


class FacebookProfileModel(BaseModel):
    page_id: str
    page_name: Optional[str] = None
    page_url: str
    phone: Optional[str] = None
    website_url: Optional[str] = None
    bio: Optional[str] = None
    category: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    hours: Optional[str] = None
    profile_picture_url: Optional[str] = None
    cover_photo_url: Optional[str] = None
    followers_count: Optional[int] = None
    likes_count: Optional[int] = None
    ads_count: Optional[int] = None
    payload_hash: str = ""
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    scraped_at: datetime = Field(default_factory=datetime.utcnow)
