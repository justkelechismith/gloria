"""
Check a running Gloria HTTP server end to end: health, token refusal, then real MCP tool calls.

    python scripts/http_smoke_test.py                          # http://127.0.0.1:8000
    python scripts/http_smoke_test.py https://your-host.example

Reads the access token from GLORIA_ACCESS_TOKEN (never printed). Spends a few CMC credits on the server.
Standard library only.
"""

import json
import os
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.environ.get("GLORIA_ACCESS_TOKEN", "").strip()
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def post(body, token=TOKEN):
    h = dict(HEADERS)
    if token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{BASE}/mcp", data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="ignore")


def rpc(method, params, id_):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}


def tool(name, args, id_):
    status, text = post(rpc("tools/call", {"name": name, "arguments": args}, id_))
    if status != 200:
        return status, {"error": text[:200]}
    result = json.loads(text)["result"]
    sc = result.get("structuredContent")
    return status, (sc.get("result", sc) if sc else json.loads(result["content"][0]["text"]))


def check(label, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    return ok


def main():
    if not TOKEN:
        sys.exit("Set GLORIA_ACCESS_TOKEN in this window first (the same value the server uses).")
    results = []
    with urllib.request.urlopen(f"{BASE}/health", timeout=30) as r:
        h = json.loads(r.read())
    results.append(check("health", h.get("status") == "ok", f"credits today: {h.get('credits_spent_today_utc')}"))

    status, _ = post(rpc("initialize", {}, 1), token="wrong-token")
    results.append(check("wrong token refused", status == 401, f"HTTP {status}"))

    status, text = post(rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": "smoke", "version": "1"}}, 2))
    name = json.loads(text)["result"]["serverInfo"]["name"] if status == 200 else None
    results.append(check("MCP initialize with token", name == "gloria", f"HTTP {status}"))

    status, text = post(rpc("tools/list", {}, 3))
    tools = [t["name"] for t in json.loads(text)["result"]["tools"]] if status == 200 else []
    results.append(check("tools listed", len(tools) == 3, ", ".join(tools)))

    status, out = tool("resolve_asset", {"query": "USDS"}, 4)
    ans = out.get("answer") or {}
    results.append(check("resolve_asset USDS (live CMC)", out.get("decision") == "ANSWER",
                         f"{out.get('decision')}: {ans.get('name')} id {ans.get('id')}, "
                         f"${ans.get('price_usd') or 0:,.4f}"))

    status, out = tool("compare_wrappers", {"asset": "gold"}, 5)
    s = ((out.get("assets") or [{}])[0]).get("summary") or {}
    results.append(check("compare_wrappers gold (unit fix)", out.get("decision") == "ANSWER"
                         and (s.get("spread_pct") or 999) < 5,
                         f"spread {s.get('spread_pct')}%, excluded: {s.get('excluded_from_price_comparison')}"))

    status, out = tool("compare_wrappers", {"asset": "silver"}, 6)
    results.append(check("compare_wrappers silver (crash fix)", out.get("decision") in ("ANSWER", "ASK", "UNKNOWN"),
                         f"{out.get('decision')}: {out.get('message', '')[:100]}"))

    with urllib.request.urlopen(f"{BASE}/health", timeout=30) as r:
        h = json.loads(r.read())
    print(f"Credits spent today on this server: {h.get('credits_spent_today_utc')} / {h.get('daily_credit_budget')}")
    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
