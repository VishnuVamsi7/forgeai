"""Env-only configuration. No secrets in code — keys are read from the
environment at runtime (GROQ_API_KEY, GEMINI_API_KEY) and never stored
here. Defaults are local-dev safe.
"""
import os

# CORS is restricted, never "*": the two Netlify frontends plus local dev.
# Override with ALLOWED_ORIGINS="https://a.example.com,https://b.example.com".
_DEFAULT_ORIGINS = (
    "https://forgeai-run.netlify.app,"
    "https://forgeai-factory.netlify.app,"
    "http://localhost:8000,http://localhost:3000"
)


class Settings:
    """Plain env-backed settings (no pydantic-settings dependency)."""

    def __init__(self) -> None:
        self.database_url: str = os.getenv(
            "DATABASE_URL", "sqlite:///./forgeai_v2.db")
        self.allowed_origins: list[str] = [
            o.strip() for o in os.getenv("ALLOWED_ORIGINS", _DEFAULT_ORIGINS).split(",")
            if o.strip()
        ]
        self.app_title: str = "ForgeAI v2 — Autonomous Software Factory"
        self.app_version: str = "2.0.0-alpha"


settings = Settings()
