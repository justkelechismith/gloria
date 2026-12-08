"""
Records one real, raw CoinMarketCap API call as evidence (required by the hackathon):
the exact request (minus the key), the HTTP status, and the response.

The call: quotes for the ticker USDS. CMC returns several DIFFERENT tokens for that one
ticker, which is the problem Gloria solves.

Run:  python scripts/api_call_evidence.py      (1 credit)
Out:  results/api_call_evidence.json
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://pro-api.coinmarketcap.com/v2/cryptocurrency/quotes/latest?symbol=USDS"


def main():
    key = os.environ.get("CMC_API_KEY")
    if not key:
        sys.exit("CMC_API_KEY is not set.")
    req = urllib.request.Request(URL, headers={"X-CMC_PRO_API_KEY": key,
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        status = resp.status
        body = json.loads(resp.read().decode())

    tokens = body.get("data", {}).get("USDS", [])
    evidence = {
        "recorded_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "request": {"method": "GET", "url": URL,
                    "headers": {"X-CMC_PRO_API_KEY": "<redacted>", "Accept": "application/json"}},
        "http_status": status,
        "what_it_shows": (f"One ticker, {len(tokens)} different tokens: "
                          + "; ".join(f"{t.get('name')} (id {t.get('id')})" for t in tokens)),
        "response": body,
    }
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    out = os.path.join(ROOT, "results", "api_call_evidence.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(evidence, f, indent=2)
    print(f"HTTP {status} | credits: {body.get('status', {}).get('credit_count')}")
    print(evidence["what_it_shows"])
    print(f"Saved {out} (key redacted)")


if __name__ == "__main__":
    main()
