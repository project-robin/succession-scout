"""Typed application configuration loaded from environment and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings for SuccessionScout."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Nace.AI Drex (Required for live scoring)
    nace_api_key: str = Field(default="", alias="NACE_API_KEY")
    nace_base_url: str = Field(default="https://console.nace.ai", alias="NACE_BASE_URL")
    drex_model_primary: str = Field(default="drex-max-v1.2", alias="DREX_MODEL_PRIMARY")
    drex_model_finance: str = Field(default="drex-max-finance", alias="DREX_MODEL_FINANCE")
    drex_timeout_seconds: float = Field(default=30.0, alias="DREX_TIMEOUT_SECONDS")

    # Local Persistence
    duckdb_path: Path = Field(default=Path("data/succession_scout.duckdb"), alias="DUCKDB_PATH")
    raw_data_dir: Path = Field(default=Path("data/raw"), alias="RAW_DATA_DIR")

    # Optional Web / Review Discovery Keys
    serper_api_key: str = Field(default="", alias="SERPER_API_KEY")
    google_places_api_key: str = Field(default="", alias="GOOGLE_PLACES_API_KEY")

    # Optional Activation / Orchestration Keys
    crm_webhook_url: str = Field(default="", alias="CRM_WEBHOOK_URL")
    hubspot_access_token: str = Field(default="", alias="HUBSPOT_ACCESS_TOKEN")
    lob_api_key: str = Field(default="", alias="LOB_API_KEY")
    trigger_secret_key: str = Field(default="", alias="TRIGGER_SECRET_KEY")

    # Default Cohort Configuration
    default_state: str = "TX"
    default_naics: str = "238220"
    default_min_loan: float = 150000.0
    default_min_age_years: int = 30

    @property
    def drex_systemone_url(self) -> str:
        """Return normalized Nace.AI System One endpoint URL."""
        base = self.nace_base_url.strip().rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/systemone"
        if base.endswith("/v1/systemone"):
            return base
        return f"{base}/v1/systemone"

    @property
    def drex_models_url(self) -> str:
        """Return normalized Nace.AI models endpoint URL."""
        base = self.nace_base_url.strip().rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/models"
        if base.endswith("/v1/systemone"):
            return base[: -len("/systemone")] + "/models"
        return f"{base}/v1/models"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
