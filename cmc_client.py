"""
Thin, dependency-free client for the CoinMarketCap Pro API.

- Reads the API key from the CMC_API_KEY environment variable (never from code).
- Raises CMCError with CMC's own error message on failure.
- Keeps a running count of API credits used, so the tool can report its cost.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://pro-api.coinmarketcap.com"


class CMCError(Exception):
    def __init__(self, status, message, path):
        super().__init__(f"CMC {status} on {path}: {message}")
        self.status = status
        self.message = message
        self.path = path


class CMCClient:
    def __init__(self, api_key=None, timeout=20, retries=3):
        self.api_key = api_key or os.environ.get("CMC_API_KEY")
        if not self.api_key:
            raise RuntimeError("CMC_API_KEY is not set in the environment.")
        self.timeout = timeout
        self.retries = retries
        self.credits_used = 0
        self.calls = []  # (path, credits) - shown in the evidence card

    def get(self, path, **params):
        params = {k: v for k, v in params.items() if v is not None}
        url = BASE_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(
            url, headers={"X-CMC_PRO_API_KEY": self.api_key, "Accept": "application/json"})
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode())
                break
            except urllib.error.HTTPError as e:
                try:
                    body = json.loads(e.read().decode())
                except Exception:
                    body = {}
                msg = (body.get("status") or {}).get("error_message") or e.reason
                # rate limit or server hiccup: wait and retry; anything else is final
                if (e.code == 429 or e.code >= 500) and attempt < self.retries:
                    time.sleep(2 ** attempt)
                    continue
                raise CMCError(e.code, msg, path) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < self.retries:
                    time.sleep(2 ** attempt)
                    continue
                reason = getattr(e, "reason", e)
                raise CMCError(None, f"network error after {self.retries + 1} tries: {reason}",
                               path) from None

        credits = int((body.get("status") or {}).get("credit_count") or 0)
        self.credits_used += credits
        self.calls.append((path, credits))
        return body.get("data")
