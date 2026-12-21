"""In-process response cache for the API's GET endpoints.

Every endpoint here reads data that only changes when a scheduled job writes it:
live trip updates every ~5 minutes (ingest.yml), predictions/baselines daily
(baseline.yml), static GTFS weekly (static-gtfs.yml). Recomputing on every request
costs several database round trips each time, so a short-lived copy of the finished
response is served instead. TTLs stay well under each source's own refresh cadence,
so a cached answer is never meaningfully staler than the data behind it.

Single-process, in-memory: right for one uvicorn worker on one instance (the Render
deployment). With more workers or instances each keeps its own copy, which is still
correct, just less effective.
"""

import re
import time

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# (path pattern, seconds). First match wins; paths with no match are not cached.
_TTL_RULES: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"^/health$"), 0),
    # Static GTFS (weekly refresh) and the fixed line list.
    (re.compile(r"^/lines$"), 3600),
    (re.compile(r"^/stations/static$"), 3600),
    (re.compile(r"^/stations/[^/]+/transfers$"), 3600),
    # Daily precomputed outputs.
    (re.compile(r"^/lines/[^/]+/(predict|scorecard|advisory)$"), 300),
    (re.compile(r"^/stations/[^/]+/predicted-tracks$"), 30),  # live signal calls
    # Live data (feed refreshes every ~5 minutes; the frontend polls every 30s).
    (re.compile(r"^/lines/[^/]+/(live|data-confidence|summary)$"), 30),
    (re.compile(r"^/stations$"), 30),
    (re.compile(r"^/stations/[^/]+/board$"), 30),
    (re.compile(r"^/trips/"), 30),
    (re.compile(r"^/alerts$"), 60),
]

# Bound memory: station boards and trip pages are keyed by name/id, so the key space
# is open-ended. Expired entries are dropped first, then the oldest.
_MAX_ENTRIES = 2000

# key -> (expires_at, status, headers, body). Module-level so tests can reset it.
_STORE: dict[str, tuple[float, int, list[tuple[bytes, bytes]], bytes]] = {}


def clear() -> None:
    """Drop every cached response (used by the test suite between tests)."""
    _STORE.clear()


def _ttl_for(path: str) -> int:
    for pattern, ttl in _TTL_RULES:
        if pattern.match(path):
            return ttl
    return 0


class ResponseCacheMiddleware:
    """Caches successful GET responses for the TTL their path's rule allows.

    Register it *before* CORSMiddleware so CORS stays the outer layer and adds its
    per-origin headers to cached responses too (Starlette makes the middleware added
    last the outermost).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._store = _STORE

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "GET":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        ttl = _ttl_for(path)
        if ttl <= 0:
            await self.app(scope, receive, send)
            return

        key = path + "?" + scope.get("query_string", b"").decode("latin-1")
        now = time.monotonic()
        hit = self._store.get(key)
        if hit is not None and hit[0] > now:
            expires_at, status, headers, body = hit
            headers = MutableHeaders(raw=list(headers))
            headers["cache-control"] = f"public, max-age={max(1, int(expires_at - now))}"
            headers["x-cache"] = "HIT"
            await send({"type": "http.response.start", "status": status, "headers": headers.raw})
            await send({"type": "http.response.body", "body": body})
            return

        start: Message | None = None
        chunks: list[bytes] = []

        async def capture(message: Message) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                start = message
                return
            if message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                assert start is not None
                body = b"".join(chunks)
                headers = MutableHeaders(raw=list(start["headers"]))
                if start["status"] == 200:
                    self._remember(key, now + ttl, start["status"], headers.raw, body)
                    headers["cache-control"] = f"public, max-age={ttl}"
                    headers["x-cache"] = "MISS"
                await send({"type": "http.response.start", "status": start["status"], "headers": headers.raw})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.app(scope, receive, capture)

    def _remember(
        self, key: str, expires_at: float, status: int, headers: list[tuple[bytes, bytes]], body: bytes
    ) -> None:
        if len(self._store) >= _MAX_ENTRIES:
            now = time.monotonic()
            for k in [k for k, v in self._store.items() if v[0] <= now]:
                del self._store[k]
            while len(self._store) >= _MAX_ENTRIES:
                del self._store[next(iter(self._store))]
        # Cached headers must not carry a per-request CORS origin; CORS re-adds it.
        kept = [(k, v) for k, v in headers if not k.lower().startswith(b"access-control-")]
        self._store[key] = (expires_at, status, kept, body)
