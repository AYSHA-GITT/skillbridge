"""
Shared Gemini client: request timeout plus a circuit breaker that protects the free quota.

* google-genai sends requests with no timeout by default, so a stalled Gemini call kept
  the request (and the page waiting on it) open indefinitely. Every client is created
  here with GEMINI_TIMEOUT_SECONDS (default 20). After a timeout the callers stop trying
  their other model names: a slow or unreachable API would make each of them wait again.
* The free tier allows a small number of requests per day for each model. Without a
  breaker, every feature kept calling an exhausted model (up to four refused requests per
  click). Clients created here remember a refusal and raise GeminiUnavailable immediately,
  without a network call, until the block ends. Callers already treat any exception as
  "try the next model, then use the built-in fallback", so they need no special handling.

The breaker lives in process memory: each server process learns about an exhausted model
with one request.
"""
import logging
import os
import re
import threading
import time
from typing import Dict, Iterable, Optional, Tuple

logger = logging.getLogger("skillbridge.gemini")

DEFAULT_TIMEOUT_SECONDS = 20.0

# Order in which generation features try the models
DEFAULT_MODELS = ("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-flash-latest")

# An exhausted daily quota is re-checked at least this often, in case the quota was raised
MAX_BLOCK_SECONDS = 3600.0
DAILY_QUOTA_BLOCK_SECONDS = 3600.0
RATE_BLOCK_SECONDS = 60.0
CREDENTIAL_BLOCK_SECONDS = 600.0
MODEL_MISSING_BLOCK_SECONDS = 3600.0
SERVER_ERROR_BLOCK_SECONDS = 30.0
NETWORK_BLOCK_SECONDS = 60.0
NETWORK_FAILURES_TO_OPEN = 2     # one slow answer is not an outage

# generate_text_within(): limits for one answer, across all the models tried
ANALYSIS_BUDGET_SECONDS = 25
ATTEMPT_SECONDS = 13                 # leaves enough time for a second model
MIN_SERVER_DEADLINE_SECONDS = 10     # with less time left, no further model is tried

_ALL = "*"
_lock = threading.Lock()
_blocked: Dict[str, Tuple[float, str]] = {}    # model (or "*") -> (monotonic deadline, reason)
_network_failures = 0


class GeminiUnavailable(RuntimeError):
    """The breaker is open: no request was sent."""

    def __init__(self, reason: str, retry_after: float):
        super().__init__(f"Gemini is temporarily unavailable ({reason}); next attempt in {int(retry_after) + 1}s")
        self.reason = reason
        self.retry_after = retry_after


def timeout_seconds() -> float:
    try:
        value = float(os.getenv("GEMINI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    except ValueError:
        value = DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def make_client(api_key: str):
    # Imported here: google-genai takes about 3 s to import, which slowed every app start.
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=api_key,
                          http_options=types.HttpOptions(timeout=int(timeout_seconds() * 1000)))
    client.models.generate_content = guarded(client.models.generate_content)
    return client


def guarded(call):
    """Wrap a generate_content function with the circuit breaker."""
    def generate_content(*args, **kwargs):
        model = str(kwargs.get("model") or (args[0] if args else ""))
        blocked = _block_for(model)
        if blocked:
            raise GeminiUnavailable(blocked[1], blocked[0])
        try:
            result = call(*args, **kwargs)
        except Exception as exc:
            _record_failure(model, exc)
            raise
        _record_success(model)
        return result
    return generate_content


def is_timeout(exc: BaseException) -> bool:
    """True if exc (or an exception it wraps) is a request timeout."""
    import httpx
    return _wraps(exc, (httpx.TimeoutException, TimeoutError))


def is_server_timeout(exc: BaseException) -> bool:
    """True if Google itself gave up (504 DEADLINE_EXCEEDED). google-genai sends our timeout
    to the server too, so a slow model normally ends this way and not as is_timeout()."""
    return getattr(exc, "code", None) == 504 or "DEADLINE_EXCEEDED" in str(exc)


def _now() -> float:
    return time.monotonic()


def generate_text_within(client, models: Iterable[str], prompt: str,
                         min_chars: int = 30) -> Optional[Tuple[str, str]]:
    """(answer, name of the model that wrote it), or None once ANALYSIS_BUDGET_SECONDS cannot fit another attempt.

    A model that is too slow is followed by the next one only if enough time is left; if
    Google does not reply at all, the other models are not tried."""
    from google.genai import types
    deadline = _now() + ANALYSIS_BUDGET_SECONDS
    for model in models:
        server_limit = min(ATTEMPT_SECONDS, int(deadline - _now() - 1))
        if server_limit < MIN_SERVER_DEADLINE_SECONDS:
            logger.warning("Gemini time limit of %ds reached; using the built-in text", ANALYSIS_BUDGET_SECONDS)
            break
        # One second more than the server, so that its answer (or its 504) can still arrive
        options = types.HttpOptions(timeout=int(min(server_limit + 1, timeout_seconds()) * 1000),
                                    headers={"X-Server-Timeout": str(server_limit)})
        try:
            resp = client.models.generate_content(
                model=model, contents=prompt, config=types.GenerateContentConfig(http_options=options))
            text = (resp.text or "").strip()
            if len(text) > min_chars:
                answered_by = getattr(resp, "model_version", None)   # an alias reports its real model
                return text, (answered_by if isinstance(answered_by, str) and answered_by else model)
        except Exception as e:
            logger.warning("Gemini %s with %s: %s", "timeout" if is_server_timeout(e) or is_timeout(e) else "error",
                           model, e)
            if is_timeout(e) and not is_server_timeout(e):
                break
    return None


def _wraps(exc: Optional[BaseException], kinds) -> bool:
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, kinds):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _block_for(model: str) -> Optional[Tuple[float, str]]:
    """(seconds left, reason) if this model must not be called now."""
    now = time.monotonic()
    with _lock:
        for key in (_ALL, model):
            entry = _blocked.get(key)
            if entry and entry[0] > now:
                return entry[0] - now, entry[1]
            if entry:
                del _blocked[key]
    return None


def _block(key: str, seconds: float, reason: str) -> None:
    seconds = max(1.0, min(seconds, MAX_BLOCK_SECONDS))
    with _lock:
        _blocked[key] = (time.monotonic() + seconds, reason)
    logger.warning("Gemini %s paused for %ds: %s", "requests" if key == _ALL else key, seconds, reason)


def _record_success(model: str) -> None:
    global _network_failures
    with _lock:
        _network_failures = 0
        _blocked.pop(model, None)


def _record_failure(model: str, exc: BaseException) -> None:
    global _network_failures
    import httpx
    code = getattr(exc, "code", None)
    text = str(exc)
    if code == 429 or "RESOURCE_EXHAUSTED" in text:
        delay = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", text)
        daily = "PerDay" in text or "per day" in text
        default = DAILY_QUOTA_BLOCK_SECONDS if daily else RATE_BLOCK_SECONDS
        _block(model, float(delay.group(1)) if delay else default,
               "daily quota used up" if daily else "rate limited")
    elif code in (401, 403) or "API_KEY_INVALID" in text or "API key not valid" in text:
        _block(_ALL, CREDENTIAL_BLOCK_SECONDS, "credentials rejected")
    elif code == 404:
        _block(model, MODEL_MISSING_BLOCK_SECONDS, "model not available")
    elif isinstance(code, int) and code >= 500:
        _block(model, SERVER_ERROR_BLOCK_SECONDS, "service error")
    elif is_timeout(exc) or _wraps(exc, (httpx.TransportError, ConnectionError)):
        with _lock:
            _network_failures += 1
            open_now = _network_failures >= NETWORK_FAILURES_TO_OPEN
        if open_now:
            _block(_ALL, NETWORK_BLOCK_SECONDS, "not reachable or too slow")


def retry_after(models: Iterable[str] = DEFAULT_MODELS) -> float:
    """Seconds until at least one of the models may be called again; 0 = now."""
    waits = []
    for model in models:
        blocked = _block_for(model)
        if not blocked:
            return 0.0
        waits.append(blocked[0])
    return min(waits) if waits else 0.0


def reset_breaker() -> None:
    """Forget every recorded failure (used by tests)."""
    global _network_failures
    with _lock:
        _blocked.clear()
        _network_failures = 0
