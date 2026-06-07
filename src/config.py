import random

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import Optional


VIEWPORT_PRESETS = [
    (1920, 1080),
    (1440, 900),
    (1366, 768),
    (1536, 864),
    (1280, 720),
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    proxy_enabled: bool = Field(False, alias="PROXY_ENABLED")
    proxy_protocol: str = Field("socks5", alias="PROXY_PROTOCOL")
    proxy_host: str = Field("127.0.0.1", alias="PROXY_HOST")
    proxy_port: int = Field(1080, alias="PROXY_PORT")
    proxy_username: Optional[str] = Field(None, alias="PROXY_USERNAME")
    proxy_password: Optional[str] = Field(None, alias="PROXY_PASSWORD")
    proxy_sticky_seconds: int = Field(600, alias="PROXY_STICKY_SECONDS", ge=60)

    camoufox_headless: bool = Field(True, alias="CAMOUFOX_HEADLESS")

    user_agent: str = Field(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36",
        alias="USER_AGENT",
    )

    viewport_width: int = Field(1920, alias="VIEWPORT_WIDTH", ge=800, le=2560)
    viewport_height: int = Field(1080, alias="VIEWPORT_HEIGHT", ge=600, le=1600)

    locale: str = Field("en-US", alias="LOCALE", min_length=2)

    output_dir: str = Field("/data", alias="OUTPUT_DIR")
    scraped_cache_file: str = Field("/data/scraped_cache.json", alias="SCRAPED_CACHE_FILE")

    max_queries_per_session: int = Field(
        10, alias="MAX_QUERIES_PER_SESSION", ge=1, le=100
    )

    gaussian_mean: float = Field(4.0, alias="GAUSSIAN_MEAN")
    gaussian_std: float = Field(1.5, alias="GAUSSIAN_STD")
    gaussian_min: float = Field(1.0, alias="GAUSSIAN_MIN")

    typing_min_interval_ms: int = Field(50, alias="TYPING_MIN_INTERVAL_MS", ge=30)
    typing_max_interval_ms: int = Field(150, alias="TYPING_MAX_INTERVAL_MS", le=300)

    browser_pool_size: int = Field(2, alias="BROWSER_POOL_SIZE", ge=1, le=10)

    redis_host: str = Field("localhost", alias="REDIS_HOST")
    redis_port: int = Field(6379, alias="REDIS_PORT")

    fb_app_id: Optional[str] = Field(None, alias="FB_APP_ID")
    fb_app_secret: Optional[str] = Field(None, alias="FB_APP_SECRET")

    fb_access_token_raw: Optional[str] = Field(None, alias="FB_ACCESS_TOKEN")

    @property
    def fb_access_token(self) -> Optional[str]:
        if self.fb_access_token_raw:
            return self.fb_access_token_raw
        if self.fb_app_id and self.fb_app_secret:
            return f"{self.fb_app_id}|{self.fb_app_secret}"
        return None

    use_graph_api_for_ads: bool = Field(False, alias="USE_GRAPH_API_FOR_ADS")
    max_pages_to_collect: int = Field(50, alias="MAX_PAGES_TO_COLLECT", ge=1, le=500)
    fb_graph_api_version: str = Field("v25.0", alias="FB_GRAPH_API_VERSION")

    fb_email: Optional[str] = Field(None, alias="FB_EMAIL")
    fb_password: Optional[str] = Field(None, alias="FB_PASSWORD")

    @property
    def has_credentials(self) -> bool:
        return bool(self.fb_email and self.fb_password)

    api_port: int = Field(8000, alias="API_PORT", ge=1024, le=65535)
    api_tokens_raw: str = Field("", alias="API_TOKENS")

    @property
    def api_tokens(self) -> list[str]:
        return [t.strip() for t in self.api_tokens_raw.split(",") if t.strip()]

    @property
    def proxy_url(self) -> Optional[str]:
        if not self.proxy_enabled:
            return None
        auth = ""
        if self.proxy_username and self.proxy_password:
            auth = f"{self.proxy_username}:{self.proxy_password}@"
        return f"{self.proxy_protocol}://{auth}{self.proxy_host}:{self.proxy_port}"

    @property
    def proxy_dict(self) -> Optional[dict]:
        if not self.proxy_enabled:
            return None
        server = f"{self.proxy_protocol}://{self.proxy_host}:{self.proxy_port}"
        result = {"server": server}
        if self.proxy_username and self.proxy_password:
            result["username"] = self.proxy_username
            result["password"] = self.proxy_password
        return result

    @property
    def random_viewport(self) -> tuple[int, int]:
        return random.choice(VIEWPORT_PRESETS)


settings = Settings()
