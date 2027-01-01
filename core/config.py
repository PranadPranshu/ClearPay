from dataclasses import dataclass, field
from os import environ
from pathlib import Path
from tomllib import load as load_toml
from typing import Mapping

from sqlalchemy import URL


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
SAMPLE_DIR = DATA_DIR / "sample_invoices"
DEFAULT_DATABASE_URL = URL.create("sqlite", database=str(DATA_DIR / "clearpay.db"))
LOCAL_SECRETS_PATH = ROOT / ".streamlit" / "secrets.toml"
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"


@dataclass(frozen=True)
class Settings:
    database_url: URL | str = field(repr=False)
    gemini_api_key: str | None = field(repr=False)
    gemini_model: str | None
    groq_api_key: str | None = field(default=None, repr=False)
    groq_model: str = DEFAULT_GROQ_MODEL
    extraction_provider: str = "gemini"
    fallback_provider: str | None = None
    extraction_budget_seconds: int = 45
    groq_timeout_seconds: int = 15
    gemini_timeout_seconds: int = 30

    @classmethod
    def load_local(cls) -> "Settings":
        try:
            with LOCAL_SECRETS_PATH.open("rb") as stream:
                local = load_toml(stream)
        except FileNotFoundError:
            local = {}
        return cls.load(local)

    @classmethod
    def load(cls, secrets: Mapping[str, object] | None = None) -> "Settings":
        local = secrets if secrets is not None else {}

        def value(name: str) -> str | None:
            configured = environ.get(name, "").strip()
            if configured:
                return configured
            supplied = local.get(name)
            if isinstance(supplied, str):
                return supplied.strip() or None
            return None

        def seconds(name: str, default: int) -> int:
            raw = value(name)
            if raw is None:
                return default
            try:
                limit = int(raw)
            except ValueError:
                return default
            return limit if 1 <= limit <= 120 else default

        groq_key = value("GROQ_API_KEY")
        primary = (value("EXTRACTION_PROVIDER") or ("groq" if groq_key else "gemini")).lower()
        fallback = (value("FALLBACK_PROVIDER") or ("gemini" if primary == "groq" else "none")).lower()
        return cls(
            database_url=value("DATABASE_URL") or DEFAULT_DATABASE_URL,
            gemini_api_key=value("GEMINI_API_KEY"),
            gemini_model=value("GEMINI_MODEL"),
            groq_api_key=groq_key,
            groq_model=value("GROQ_MODEL") or DEFAULT_GROQ_MODEL,
            extraction_provider=primary,
            fallback_provider=None if fallback == "none" else fallback,
            extraction_budget_seconds=seconds("EXTRACTION_BUDGET_SECONDS", 45),
            groq_timeout_seconds=seconds("GROQ_TIMEOUT_SECONDS", 15),
            gemini_timeout_seconds=seconds("GEMINI_TIMEOUT_SECONDS", 30),
        )
