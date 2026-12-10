from __future__ import annotations

import re
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, Optional

from backend.app.config import settings

_API_KEY_PATTERN = re.compile(r"(AIza[0-9A-Za-z\-_]{10,}|\bAQ\.[0-9A-Za-z\-_]{16,})")


class GeminiGuardError(RuntimeError):
    """Base error raised when guarded Gemini calls cannot proceed cleanly."""


class GeminiUnavailableError(GeminiGuardError):
    """Raised when no Gemini API key or SDK is configured."""


class GeminiBudgetExceededError(GeminiGuardError):
    """Raised when the app-wide, per-session, or RPM free-tier limit is reached."""


class GeminiRateLimitError(GeminiGuardError):
    """Raised when Gemini returns HTTP 429 / RESOURCE_EXHAUSTED."""


def _resolve_genai_api_error() -> type[Exception]:
    try:
        from google.genai.errors import APIError

        return APIError
    except ImportError:  # pragma: no cover - defensive fallback if SDK layout shifts
        return GeminiGuardError


_GEMINI_CALL_ERRORS: tuple[type[Exception], ...] = (
    GeminiGuardError,
    _resolve_genai_api_error(),
    OSError,
    TimeoutError,
    ValueError,
    RuntimeError,
    ConnectionError,
)


def redact_gemini_secrets(text: str) -> str:
    """Scrub API-key-like strings from error messages before logging or surfacing."""
    cleaned = _API_KEY_PATTERN.sub("[REDACTED_GEMINI_KEY]", str(text))
    raw_key = settings.gemini_api_key.strip()
    if raw_key and raw_key in cleaned:
        cleaned = cleaned.replace(raw_key, "[REDACTED_GEMINI_KEY]")
    return cleaned


class GeminiBudgetManager:
    """Thread-safe free-tier request budget, RPM limiter, and HTTP 429 cooldown tracker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.total_requests: int = 0
        self.successful_requests: int = 0
        self.failed_requests: int = 0
        self.rate_limited_429_count: int = 0
        self.session_requests: Dict[str, int] = {}
        self.rpm_timestamps: Deque[float] = deque()
        self.cooldown_until: float = 0.0
        self.last_latency_ms: Optional[float] = None
        self.last_error: Optional[str] = None

    def reset(self) -> None:
        """Reset runtime counters (intended for isolated automated tests)."""
        with self._lock:
            self.total_requests = 0
            self.successful_requests = 0
            self.failed_requests = 0
            self.rate_limited_429_count = 0
            self.session_requests.clear()
            self.rpm_timestamps.clear()
            self.cooldown_until = 0.0
            self.last_latency_ms = None
            self.last_error = None

    def reserve_call(self, session_key: str) -> None:
        """Reserve one actual Gemini API request slot before sending network traffic."""
        now = time.monotonic()
        with self._lock:
            if now < self.cooldown_until:
                wait_s = round(self.cooldown_until - now, 1)
                raise GeminiRateLimitError(
                    f"Gemini free-tier 429 cooldown active ({wait_s}s remaining); using deterministic fallback."
                )

            max_total = max(1, int(settings.gemini_max_total_requests))
            if self.total_requests >= max_total:
                raise GeminiBudgetExceededError(
                    f"Application Gemini request cap reached ({self.total_requests}/{max_total})."
                )

            max_sess = max(1, int(settings.gemini_max_session_requests))
            sess_count = self.session_requests.get(session_key, 0)
            if sess_count >= max_sess:
                raise GeminiBudgetExceededError(
                    f"Session Gemini request cap reached ({sess_count}/{max_sess})."
                )

            while self.rpm_timestamps and (now - self.rpm_timestamps[0]) >= 60.0:
                self.rpm_timestamps.popleft()
            max_rpm = max(1, int(settings.gemini_rpm_limit))
            if len(self.rpm_timestamps) >= max_rpm:
                raise GeminiBudgetExceededError(
                    f"Gemini per-minute rate limit reached ({max_rpm} RPM); using deterministic fallback."
                )

            if len(self.session_requests) >= 500 and session_key not in self.session_requests:
                oldest = next(iter(self.session_requests))
                del self.session_requests[oldest]

            self.total_requests += 1
            self.session_requests[session_key] = sess_count + 1
            self.rpm_timestamps.append(now)

    def record_success(self, latency_ms: float) -> None:
        with self._lock:
            self.successful_requests += 1
            self.last_latency_ms = round(latency_ms, 2)
            self.last_error = None

    def record_failure(self, exc: Exception, *, is_429: bool = False) -> None:
        with self._lock:
            self.failed_requests += 1
            self.last_error = redact_gemini_secrets(str(exc))[:240]
            if is_429:
                self.rate_limited_429_count += 1
                self.cooldown_until = time.monotonic() + 60.0

    def status(self, session_key: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            max_total = max(1, int(settings.gemini_max_total_requests))
            return {
                "gemini_configured": bool(settings.gemini_api_key.strip()),
                "gemini_model": settings.gemini_model,
                "total_requests_used": self.total_requests,
                "max_total_requests": max_total,
                "remaining_requests": max(0, max_total - self.total_requests),
                "successful_requests": self.successful_requests,
                "failed_requests": self.failed_requests,
                "rate_limited_429_count": self.rate_limited_429_count,
                "session_requests_used": self.session_requests.get(session_key, 0) if session_key else None,
                "max_session_requests": int(settings.gemini_max_session_requests),
                "rpm_limit": int(settings.gemini_rpm_limit),
                "cooldown_active": time.monotonic() < self.cooldown_until,
                "last_latency_ms": self.last_latency_ms,
            }


gemini_budget = GeminiBudgetManager()


def has_gemini_api_key() -> bool:
    return bool(settings.gemini_api_key.strip())


def _is_http_429(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status_code == 429:
        return True
    msg = str(exc).upper()
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg or "QUOTA" in msg


def _is_non_retryable_client_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status_code, int) and status_code in (400, 401, 403, 404, 422, 429):
        return True
    return _is_http_429(exc)


def build_gemini_client() -> Any:
    """Construct a Google GenAI SDK client with secretless error handling and bounded HTTP timeout."""
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise GeminiUnavailableError("MEDRELAY_GEMINI_API_KEY is not configured.")
    from google import genai
    from google.genai import types

    timeout_ms = max(2000, int(float(settings.gemini_timeout_seconds) * 1000))
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=timeout_ms,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def create_guarded_interaction(
    *,
    session_key: str,
    model: Optional[str] = None,
    timeout_seconds: Optional[float] = None,
    **interaction_kwargs: Any,
) -> Any:
    """Execute one Interactions API request strictly within budget, retry, timeout, and 429 guards."""
    if not has_gemini_api_key():
        raise GeminiUnavailableError("MEDRELAY_GEMINI_API_KEY is not configured.")

    target_model = (model or settings.gemini_model).strip() or settings.gemini_model
    timeout_s = float(timeout_seconds or settings.gemini_timeout_seconds)
    max_attempts = 1 + max(0, min(1, int(settings.gemini_max_retries)))

    gen_cfg = dict(interaction_kwargs.pop("generation_config", None) or {})
    gen_cfg.setdefault("max_output_tokens", min(1024, int(settings.gemini_max_output_tokens)))

    client: Any = build_gemini_client()
    last_exc: Optional[Exception] = None

    for attempt in range(max_attempts):
        gemini_budget.reserve_call(session_key)
        started = time.perf_counter()
        try:
            response = client.interactions.create(
                model=target_model,
                generation_config=gen_cfg,
                timeout=timeout_s,
                automatic_continuation=False,
                **interaction_kwargs,
            )
            gemini_budget.record_success((time.perf_counter() - started) * 1000.0)
            return response
        except _GEMINI_CALL_ERRORS as exc:
            is_429 = _is_http_429(exc)
            gemini_budget.record_failure(exc, is_429=is_429)
            last_exc = exc
            if is_429:
                raise GeminiRateLimitError(
                    "Gemini free-tier quota/rate limit (HTTP 429) reached; falling back deterministically."
                ) from exc
            if _is_non_retryable_client_error(exc) or attempt >= max_attempts - 1:
                raise GeminiGuardError(redact_gemini_secrets(str(exc))) from exc

    raise GeminiGuardError(redact_gemini_secrets(str(last_exc or "Gemini request failed")))
