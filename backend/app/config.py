from __future__ import annotations

import json
from functools import lru_cache
from typing import Dict, List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Shared Calendar Sync & MCP API"
    environment: str = "development"

    # Google OAuth & Shared Calendar
    google_client_id: str = ""
    google_client_secret: str = ""
    google_shared_calendar_id: str = ""

    # MongoDB Atlas
    mongodb_uri: str = ""
    mongodb_db_name: str = "shared_calendar"

    # Security / Auth
    mcp_bearer_token: str = ""
    mcp_user_tokens_json: str = ""
    backend_internal_api_key: str = ""
    default_mcp_user_email: str = ""

    # CORS
    frontend_origins: str = "http://localhost:3000"

    # Scheduling Defaults
    default_timezone: str = "Asia/Kolkata"
    workday_start_hour: int = Field(default=9, ge=0, le=23)
    workday_end_hour: int = Field(default=18, ge=1, le=24)

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.frontend_origins.split(",") if o.strip()]

    @property
    def mcp_user_tokens(self) -> Dict[str, str]:
        if not self.mcp_user_tokens_json.strip():
            return {}
        try:
            parsed = json.loads(self.mcp_user_tokens_json)
            if isinstance(parsed, dict):
                return {str(k): str(v).lower() for k, v in parsed.items()}
        except json.JSONDecodeError:
            return {}
        return {}


@lru_cache
def get_settings() -> Settings:
    return Settings()
