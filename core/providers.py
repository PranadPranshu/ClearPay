"""Bounded provider selection for synchronous workflow callers."""
import asyncio
from collections.abc import Callable
from time import monotonic

from core.config import Settings
from core.extraction import ExtractionError, GeminiExtractor, TRANSIENT_STATUS_CODES
from core.groq_extraction import GroqExtractor
from core.schemas import InvoiceExtract


RETRYABLE = {
    "timeout", "connection", "invalid_response", "document_limit",
    *(f"http_{status}" for status in TRANSIENT_STATUS_CODES),
}


class ProviderExtractor:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.primary = settings.extraction_provider
        self.fallback = settings.fallback_provider
        self.providers = {"gemini": GeminiExtractor(settings), "groq": GroqExtractor(settings)}
        self.models = {"gemini": settings.gemini_model, "groq": settings.groq_model}
        self.timeouts = {"gemini": settings.gemini_timeout_seconds, "groq": settings.groq_timeout_seconds}
        self.details: dict = {}

    def __call__(
        self, contents: bytes, *, on_attempt: Callable[[dict], None] | None = None,
    ) -> InvoiceExtract:
        return asyncio.run(self.extract(contents, on_attempt=on_attempt))

    async def extract(self, contents: bytes, *, on_attempt: Callable[[dict], None] | None = None) -> InvoiceExtract:
        started = monotonic()
        deadline = started + self.settings.extraction_budget_seconds
        history = []
        self.details = {
            "configured_primary_provider": self.primary,
            "configured_model": self.models.get(self.primary),
            "actual_provider": None,
            "actual_model": None,
            "route": None,
            "attempts": 0,
            "error_category": None,
            "fallback_reason": None,
            "attempt_history": history,
        }
        try:
            if self.primary not in self.providers or (
                self.fallback is not None and self.fallback not in self.providers
            ):
                self.details["error_category"] = "configuration"
                raise ExtractionError("Select groq or gemini as the extraction provider.", category="configuration")

            plan = [self.primary]
            if self.fallback and self.fallback != self.primary:
                plan.append(self.fallback)
            for index, name in enumerate(plan, 1):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    self.details["error_category"] = "budget_exhausted"
                    raise ExtractionError("The total extraction time budget expired.", category="budget_exhausted")
                timeout = min(remaining, self.timeouts[name])
                provider = self.providers[name]
                attempt_started = monotonic()
                self.details["attempts"] = index
                if on_attempt is not None:
                    on_attempt({
                        "attempts": index, "attempt_provider": name, "configured_model": self.models[name],
                        "fallback_reason": self.details["fallback_reason"],
                    })
                failure = None
                try:
                    async with asyncio.timeout(timeout):
                        invoice = await provider.extract_once(contents, timeout=timeout)
                except TimeoutError:
                    failure = ExtractionError(f"{name.title()} extraction timed out.", category="timeout")
                except ExtractionError as error:
                    failure = error
                record = {
                    "provider": name, "configured_model": self.models[name],
                    "actual_model": provider.details.get("actual_model"),
                    "route": provider.details.get("route"),
                    "request_sent": provider.details.get("request_sent", False),
                    "duration_ms": int((monotonic() - attempt_started) * 1000),
                    "error_category": failure.category if failure else None,
                }
                history.append(record)
                self.details["route"] = record["route"]
                self.details["configured_model"] = record["configured_model"]
                if failure is None:
                    self.details.update(actual_provider=name, actual_model=record["actual_model"], error_category=None)
                    return invoice
                self.details["error_category"] = failure.category
                if index == len(plan) or failure.category not in RETRYABLE:
                    raise failure
                if deadline <= monotonic():
                    self.details["error_category"] = "budget_exhausted"
                    raise ExtractionError(
                        "The total extraction time budget expired before fallback.",
                        category="budget_exhausted",
                    ) from None
                self.details["fallback_reason"] = failure.category
        finally:
            self.details["extraction_elapsed_ms"] = int((monotonic() - started) * 1000)
