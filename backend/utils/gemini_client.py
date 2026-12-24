"""
Shared Gemini client settings.

google-genai sends requests with no timeout by default, so a stalled Gemini call kept
the request (and the page waiting on it) open indefinitely. Every client is created
here with GEMINI_TIMEOUT_SECONDS (default 20). After a timeout the callers stop trying
their other model names: a slow or unreachable API would make each of them wait again.
"""
import os

DEFAULT_TIMEOUT_SECONDS = 20.0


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
    return genai.Client(api_key=api_key,
                        http_options=types.HttpOptions(timeout=int(timeout_seconds() * 1000)))


def is_timeout(exc: BaseException) -> bool:
    """True if exc (or an exception it wraps) is a request timeout."""
    import httpx
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            return True
        exc = exc.__cause__ or exc.__context__
    return False
