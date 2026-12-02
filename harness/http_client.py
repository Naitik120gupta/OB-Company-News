from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from .models import Attempt, HttpAudit

# Same retry policy as the published runs. A request's latency is its last attempt: retry waits are not counted.
RETRYABLE = {429, 500, 502, 503}
SECRET_HEADER_PARTS = ("authorization", "key", "token", "secret", "password")

_SESSIONS: dict[str, requests.Session] = {}
_SESSIONS_LOCK = threading.Lock()


def session_for(url: str) -> requests.Session:
    """The kept-open session for the URL's host. Its first use opens the connection with an untimed HEAD request,
    so a timed call pays no DNS, TCP or TLS setup."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(origin)
        if session is None:
            session = requests.Session()
            try:
                session.head(origin, timeout=10, allow_redirects=False)
            except requests.RequestException:
                pass
            _SESSIONS[origin] = session
    return session


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        key: "***REDACTED***" if any(part in key.lower() for part in SECRET_HEADER_PARTS) else value
        for key, value in headers.items()
    }


def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: int = 60,
    max_attempts: int = 4,
) -> HttpAudit:
    session = session_for(url)
    started_at = now()
    attempts: list[Attempt] = []
    payload: Any = None
    status: int | None = None
    error = ""
    ok = False

    for index in range(max_attempts):
        attempt_started = time.perf_counter()
        # Top-level audit fields describe the last attempt; earlier attempts live in `attempts`.
        status, payload, ok = None, None, False
        try:
            response = session.request(
                method, url, headers=headers, params=params, json=body, timeout=timeout
            )
            status = response.status_code
            try:
                payload = response.json()
            except ValueError:
                payload = {"_raw": (response.text or "")[:8000]}
            elapsed = round((time.perf_counter() - attempt_started) * 1000)
            ok = response.ok
            error = "" if ok else f"HTTP {status}: {str(payload)[:400]}"
            attempts.append(Attempt(number=index + 1, status_code=status, latency_ms=elapsed, ok=ok, error=error))
            if ok or status not in RETRYABLE or index + 1 == max_attempts:
                break
            time.sleep(8 * (index + 1))
        except requests.RequestException as exc:
            elapsed = round((time.perf_counter() - attempt_started) * 1000)
            error = f"{type(exc).__name__}: {exc}"
            attempts.append(Attempt(number=index + 1, latency_ms=elapsed, ok=False, error=error))
            if index + 1 == max_attempts:
                break
            time.sleep(4 * (index + 1))

    return HttpAudit(
        method=method,
        url=url,
        request={"headers": redact_headers(headers), "body": body, "params": params},
        response=payload,
        ok=ok,
        status_code=status,
        error=error,
        attempts=attempts,
        latency_ms=attempts[-1].latency_ms,
        started_at=started_at,
        ended_at=now(),
    )

