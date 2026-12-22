from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "STORYFLICKS API"
    app_env: str = "development"
    api_v1_prefix: str = "/api"
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str

    scheduler_secret: str = ""
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    # Keep test mode as the safe default; live payments require explicit opt-in.
    stripe_mode: Literal["test", "live"] = "test"
    # Read through Settings (not os.getenv) so values in .env are picked up:
    # pydantic-settings loads .env itself and does not export it to os.environ.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # Studio assistant (tool calling + Google Search grounding). Leave empty to
    # use gemini_model; set it if the default model does not support tools.
    gemini_agent_model: str = ""
    agent_daily_message_limit: int = 200
    agent_max_tool_rounds: int = 8
    frontend_base_url: str = "http://localhost:3000"
    story_assets_bucket: str = "story-assets"
    # Audiobook chapters live here, never in story-assets: that bucket is
    # images-only with a 10 MB limit and chapters run 10-40 minutes each.
    audiobook_audio_bucket: str = "audiobook-audio"
    # The audio files live in the Santoori / ORBIT Supabase project
    # (ref fmqexveebybpdohmqanx), in the audiobook-audio bucket there.
    # The API only needs the base URL to build public audio URLs; the
    # service key is used by scripts/upload_crossing_ubuntu_audio.py for
    # the one-off chapter upload, never by the API itself.
    orbit_supabase_url: str = ""
    orbit_supabase_service_role_key: str = ""
    cors_origins: list[str] = ["http://localhost:3000"]
    rate_limit_enabled: bool = True
    # Number of trusted proxies in front of the API (Render adds one X-Forwarded-For hop).
    rate_limit_proxy_hops: int = 1

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def supabase_rest_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/rest/v1"

    @property
    def supabase_auth_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
