"""Typed application settings, loaded from .env."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    # LLM (OpenRouter)
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_model: str
    # AI Passport
    passport_provider: str
    # ServiceNow AI Control Tower (used when passport_provider == "servicenow")
    servicenow_instance_url: str
    servicenow_passport_verify_path: str
    servicenow_auth_token: str
    # Application
    flask_secret_key: str
    port: int
    log_level: str
    # Paths
    seed_db_path: Path
    db_path: Path


def load_settings() -> Settings:
    return Settings(
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        openrouter_base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        passport_provider=os.getenv("PASSPORT_PROVIDER", "stub"),
        servicenow_instance_url=os.getenv("SERVICENOW_INSTANCE_URL", ""),
        servicenow_passport_verify_path=os.getenv("SERVICENOW_PASSPORT_VERIFY_PATH", ""),
        servicenow_auth_token=os.getenv("SERVICENOW_AUTH_TOKEN", ""),
        flask_secret_key=os.getenv("FLASK_SECRET_KEY", "change-me"),
        port=int(os.getenv("PORT", "5000")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        seed_db_path=BASE_DIR / "data" / "seed.db",
        db_path=BASE_DIR / "data" / "erphero.db",
    )


settings = load_settings()
