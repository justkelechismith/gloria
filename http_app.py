"""
Gloria over HTTP: the same MCP tools at a URL, so any MCP client can connect without installing anything.

    python mcp_server.py --http                      # local test on http://127.0.0.1:8000/mcp
    python mcp_server.py --http --host 0.0.0.0       # on a host (reads $PORT if set)

A public URL spends the server's CMC credits on every visitor's call, so HTTP mode is
protected by default:

  GLORIA_ACCESS_TOKEN     required. Clients send it as "Authorization: Bearer <token>" or as
                          ?token=<token> on the URL (for clients that can't set headers).
                          Without it the server refuses to start unless --public is given.
  GLORIA_RATE_PER_MIN     requests per minute per client address (default 60).
  GLORIA_DAILY_CREDITS    CMC credits all visitors together may spend per UTC day (default 10000).
                          When reached, tools answer ERROR and the agent is told to state no figures.
  GLORIA_TRUST_PROXY      "1" (default) uses the address the host's proxy reports in
                          X-Forwarded-For (rightmost entry). Set "0" when not behind a proxy.

GET /health needs no token and shows status, credits spent today and the daily budget.
The budget is kept in memory, so it resets if the server restarts.
"""

import hmac
import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from urllib.parse import parse_qs

MAX_BODY = 64 * 1024        # an MCP tool call is a few hundred bytes
MAX_TRACKED_CLIENTS = 5000


class CreditBudget:
    """Credits spent per UTC day across every request. limit=None means unlimited (stdio)."""

    def __init__(self, limit=None):
        self.limit, self.day, self.spent = limit, None, 0
        self._lock = threading.Lock()

    def _roll(self):
        today = datetime.now(timezone.utc).date()
        if today != self.day:
            self.day, self.spent = today, 0

    def exhausted(self):
        with self._lock:
            self._roll()
            return self.limit is not None and self.spent >= self.limit

    def add(self, credits):
        with self._lock:
            self._roll()
            self.spent += max(int(credits or 0), 0)

    def status(self):
        with self._lock:
            self._roll()
            return {"credits_spent_today_utc": self.spent, "daily_credit_budget": self.limit}


class RateLimiter:
    """Sliding one-minute window per client address."""

    def __init__(self, per_minute):
        self.per_minute, self.hits = per_minute, {}
        self._lock = threading.Lock()

    def allow(self, key, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self.hits) > MAX_TRACKED_CLIENTS:   # drop idle clients
                self.hits = {k: q for k, q in self.hits.items() if q and now - q[-1] < 60}
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False, int(60 - (now - q[0])) + 1
            q.append(now)
            return True, 0


async def _send_json(send, status, body, headers=()):
    data = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(data)).encode()), *headers]})
    await send({"type": "http.response.body", "body": data})


class Guard:
    """ASGI middleware in front of the MCP app: health check, access token, rate limit, body cap."""

    def __init__(self, app, token, limiter, budget, trust_proxy=True):
        self.app, self.token, self.limiter, self.budget = app, token, limiter, budget
        self.trust_proxy = trust_proxy

    def _client(self, scope, headers):
        if self.trust_proxy and headers.get("x-forwarded-for"):
            return headers["x-forwarded-for"].split(",")[-1].strip()
        return (scope.get("client") or ("unknown",))[0]

    def _authorised(self, scope, headers):
        if not self.token:
            return True
        supplied = ""
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
        if not supplied:
            qs = parse_qs((scope.get("query_string") or b"").decode(errors="ignore"))
            supplied = (qs.get("token") or [""])[0]
        return bool(supplied) and hmac.compare_digest(supplied.encode(), self.token.encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode(errors="ignore") for k, v in scope.get("headers", [])}

        if scope["path"] == "/health" and scope["method"] == "GET":
            return await _send_json(send, 200, {"status": "ok", "service": "gloria",
                                                "auth_required": bool(self.token),
                                                **self.budget.status()})

        if not self._authorised(scope, headers):
            return await _send_json(send, 401, {"error": "missing or wrong access token"},
                                    [(b"www-authenticate", b"Bearer")])

        ok, retry = self.limiter.allow(self._client(scope, headers))
        if not ok:
            return await _send_json(send, 429, {"error": "rate limit reached, slow down",
                                                "retry_after_s": retry},
                                    [(b"retry-after", str(retry).encode())])

        try:
            if int(headers.get("content-length") or 0) > MAX_BODY:
                return await _send_json(send, 413, {"error": "request too large"})
        except ValueError:
            return await _send_json(send, 400, {"error": "bad content-length"})

        return await self.app(scope, receive, send)


def build_app(server, budget, token=None, per_minute=60, trust_proxy=True, host="127.0.0.1"):
    """The MCP streamable-HTTP app (stateless, plain JSON responses) behind the Guard."""
    try:  # MCP SDK v2
        inner = server.streamable_http_app(stateless_http=True, json_response=True, host=host,
                                           max_request_body_size=MAX_BODY)
    except TypeError:  # SDK v1 (FastMCP) takes these as settings instead
        server.settings.stateless_http = True
        server.settings.json_response = True
        inner = server.streamable_http_app()
    return Guard(inner, token, RateLimiter(per_minute), budget, trust_proxy)


def serve(server, budget, host, port, allow_public=False):
    import uvicorn

    token = os.environ.get("GLORIA_ACCESS_TOKEN", "").strip()
    if not token and not allow_public:
        raise SystemExit(
            "Refusing to start HTTP mode without GLORIA_ACCESS_TOKEN: anyone with the URL could spend\n"
            "your CMC credits. Set the variable, or pass --public if you really want an open server.")
    if not os.environ.get("CMC_API_KEY"):
        raise SystemExit("CMC_API_KEY is not set.")
    budget.limit = int(os.environ.get("GLORIA_DAILY_CREDITS", "10000"))
    app = build_app(server, budget, token=token or None,
                    per_minute=int(os.environ.get("GLORIA_RATE_PER_MIN", "60")),
                    trust_proxy=os.environ.get("GLORIA_TRUST_PROXY", "1") != "0", host=host)
    print(f"Gloria MCP over HTTP on http://{host}:{port}/mcp  "
          f"(token {'required' if token else 'NOT required'}, "
          f"{budget.limit} credits/day, health at /health)", flush=True)
    # No colour codes: Windows consoles and transcripts show them as "←[32m" noise.
    uvicorn.run(app, host=host, port=port, log_level="info", proxy_headers=False, use_colors=False)
