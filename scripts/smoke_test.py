"""
Smoke test: calls the MCP server's three tools directly with your real key,
before connecting them to Claude Desktop. Uses a handful of credits.

Run:  python scripts/smoke_test.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mcp_server  # noqa: E402


def show(title, result, keys):
    print("=" * 70)
    print(title)
    print("=" * 70)
    print(json.dumps({k: result.get(k) for k in keys}, indent=2, default=str)[:1500])


r = mcp_server.resolve_asset("USDS")
show("resolve_asset('USDS')", r, ["decision", "why", "rank_anomaly", "evidence"])
if r.get("answer"):
    print("Answer:", r["answer"]["name"], "| price", r["answer"]["price_usd"])

r = mcp_server.resolve_asset("USDC", "arbitrum")
show("resolve_asset('USDC', 'arbitrum')", r, ["decision", "chain_resolved", "evidence"])
if r.get("related_variants"):
    print("First related copy:", r["related_variants"][0])

r = mcp_server.resolve_asset("META")
show("resolve_asset('META')", r, ["decision", "question", "why_asking"])

r = mcp_server.compare_wrappers("NVDA")
if r.get("assets"):
    show("compare_wrappers('NVDA')", r["assets"][0], ["asset", "wrappers_total", "summary"])
else:
    show("compare_wrappers('NVDA')", r, ["decision", "message"])

r = mcp_server.ticker_lookalikes()
show("ticker_lookalikes()", r, ["active_tokens", "pct_sharing", "most_shared"])

print("\nAll three tools ran. If you see no ERROR decisions above, Gloria is ready for Claude Desktop.")
