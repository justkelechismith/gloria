"""
Live re-check of the stress-test fixes against the real CMC API (about 20 credits).

    python scripts/live_checks.py

Prints one line per check and saves the full responses to results/live_checks.json.
"""

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import resolver  # noqa: E402
import rwa  # noqa: E402
from cmc_client import CMCClient  # noqa: E402

RESOLVE = [  # (query, chain, what we expect to see)
    ("$toad", None, "cashtag: $TOAD vs TOAD ranked together (ANSWER only if one clearly dominates)"),
    ("$gold", None, "cashtag: $GOLD vs GOLD"),
    ("$REI", None, "cashtag: possible duplicate listing $REI / REI"),
    ("$HACHI", None, "cashtag: possible duplicate listing $HACHI / HACHI"),
    ("$pepe", None, "cashtag: real PEPE wins"),
    ("USDC", "ethereum classic", "UNKNOWN that says where USDC IS listed"),
    ("TRUMP", None, "OFFICIAL TRUMP; inactive list capped, fakes kept"),
    ("0xe3f5a90f9cb311505cd691a46596599aa1a0ad7d", None, "chain names both Wemix and Moonriver"),
    ("", None, "input error, no API call"),
]
WRAPPERS = [
    ("tesla", "name mapped to TSLA"),
    ("gold", "gram-priced wrappers excluded, spread under a few %"),
    ("silver", "no crash"),
    ("TSLA", "stale Hyperliquid price flagged"),
]


def short_resolve(r):
    d = r.get("decision")
    if d == "ANSWER":
        a = r["answer"]
        out = f"ANSWER {a['name']} ({a['symbol']}, id {a['id']}) chain={a.get('chain')}"
    elif d == "ASK":
        out = "ASK between " + "; ".join(f"{o['name']} ({o['symbol']})" for o in r.get("options", [])[:5])
    else:
        out = f"{d}: {(r.get('message') or '')[:160]}"
    extra = []
    if r.get("inactive_total"):
        extra.append(f"inactive {len(r['inactive'])} shown / {r['inactive_total']} total")
    if r.get("exists_on_other_chains"):
        e = r["exists_on_other_chains"][0]
        extra.append(f"exists on {e['chains_total']} chains")
    if r.get("others"):
        extra.append("others: " + ", ".join(f"{o['name']} ({o['symbol']})" for o in r["others"][:3]))
    return out + ("  | " + " | ".join(extra) if extra else "")


def short_wrappers(r):
    if r.get("decision") not in ("ANSWER", "ASK"):
        return f"{r.get('decision')}: {r.get('message', '')[:160]}"
    a = r["assets"][0]
    s = a.get("summary") or {}
    stale = [w["token"] for w in a["wrappers"] if any(f.startswith("stale price") for f in w["flags"])]
    return (f"{r['decision']} {a['asset']} via {r.get('matched_by')}: {s.get('live_wrappers')} live, "
            f"spread {s.get('spread_pct')}%, excluded {s.get('excluded_from_price_comparison')}, stale {stale}")


def main():
    if not os.environ.get("CMC_API_KEY"):
        sys.exit("Set CMC_API_KEY in this window first.")
    client = CMCClient()
    tokens = resolver.load_map(client)
    saved = {"checked_at_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), "resolve": [], "wrappers": []}
    for q, chain, expect in RESOLVE:
        try:
            r = resolver.resolve(q, chain, client=CMCClient(), tokens=tokens)
            line = short_resolve(r)
        except Exception as e:  # report, keep going
            r, line = {"error": repr(e)}, f"CRASH {e!r}"
        print(f"resolve {q!r}{' on ' + chain if chain else ''}\n    expect: {expect}\n    got:    {line}")
        saved["resolve"].append({"query": q, "chain": chain, "expect": expect, "summary": line, "result": r})
    for a, expect in WRAPPERS:
        try:
            r = rwa.compare_wrappers(a, CMCClient(), tokens_map=tokens)
            line = short_wrappers(r)
        except Exception as e:
            r, line = {"error": repr(e)}, f"CRASH {e!r}"
        print(f"compare_wrappers {a!r}\n    expect: {expect}\n    got:    {line}")
        saved["wrappers"].append({"asset": a, "expect": expect, "summary": line, "result": r})
    out = os.path.join(ROOT, "results", "live_checks.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=2, default=str)
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
