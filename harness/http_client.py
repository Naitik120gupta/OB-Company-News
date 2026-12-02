from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

from .models import Attempt, HttpAudit

# Same retry policy as the published runs. A request's latency is its last attempt: retry waits and connection
# setup are not counted.
RETRYABLE = {429, 500, 502, 503}
SECRET_HEADER_PARTS = ("authorization", "key", "token", "secret", "password")

_SESSIONS: dict[str, requests.Session] = {}
_SESSIONS_LOCK = threading.Lock()
_CONNECT = threading.local()


def connect_ms() -> float:
    """Milliseconds this thread has spent opening connections (DNS, TCP and TLS) so far. A timer subtracts the
    change over the call it times, so no latency includes our connection setup, whichever call opens one."""
    return getattr(_CONNECT, "ms", 0.0)


def _timed(connection_cls: type) -> type:
    class TimedConnection(connection_cls):
        def connect(self) -> None:
            started = time.perf_counter()
            try:
                super().connect()
            finally:
                _CONNECT.ms = connect_ms() + (time.perf_counter() - started) * 1000

    return TimedConnection


class _HTTPPool(HTTPConnectionPool):
    ConnectionCls = _timed(HTTPConnection)


class _HTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _timed(HTTPSConnection)


class _TimedAdapter(HTTPAdapter):
    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _HTTPPool, "https": _HTTPSPool}


def session_for(url: str) -> requests.Session:
    """The kept-open session for the URL's host, so calls reuse its connections."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(origin)
        if session is None:
            session = requests.Session()
            adapter = _TimedAdapter()
            session.mount("http://", adapter)
            session.mount("https://", adapter)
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
        connect_before = connect_ms()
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
            elapsed = round((time.perf_counter() - attempt_started) * 1000 - (connect_ms() - connect_before))
            ok = response.ok
            error = "" if ok else f"HTTP {status}: {str(payload)[:400]}"
            attempts.append(Attempt(number=index + 1, status_code=status, latency_ms=elapsed, ok=ok, error=error))
            if ok or status not in RETRYABLE or index + 1 == max_attempts:
                break
            time.sleep(8 * (index + 1))
        except requests.RequestException as exc:
            elapsed = round((time.perf_counter() - attempt_started) * 1000 - (connect_ms() - connect_before))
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

