"""
Chain scan: measures how CMC tokens spread across chains, and confirms the shape
of CMC's per-chain (contract_address) data before the resolver relies on it.

For CMC's top N active tokens it fetches /v2/cryptocurrency/info (100 ids per call)
and reports:
  - how many tokens live on more than one chain, and on how many
  - every chain name CMC uses (input for the chain alias registry)
  - bridged / wrapped / migrated variants that share a ticker with an original
  - the same contract address appearing on several chains
  - a raw sample of one token's contract_address field (format check)

Run:  python scripts/chain_scan.py          (top 1000 by default, about 10 credits)
      python scripts/chain_scan.py 2000
Out:  deployments_cache.json (reused by the resolver), results/chain_report.json
"""

import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RESULTS = os.path.join(ROOT, "results")
from collections import Counter, defaultdict

import resolver
from cmc_client import CMCClient, CMCError

TOP_N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
VARIANT_WORDS = re.compile(r"\b(bridged|wrapped|binance-peg|peg|portal|wormhole|\(old\)|\(new\)|"
                           r"legacy|v1|v2|migrated)\b|\.e\b", re.I)


def main():
    client = CMCClient()
    tokens = resolver.load_map(client)
    active = sorted((t for t in tokens if t.get("listing_status") == "active" and t.get("rank")),
                    key=lambda t: t["rank"])[:TOP_N]
    print(f"Scanning chain deployments for top {len(active)} active tokens...")

    deployments, sample = {}, None
    for i in range(0, len(active), 100):
        batch = active[i:i + 100]
        try:
            data = client.get("/v2/cryptocurrency/info",
                              id=",".join(str(t["id"]) for t in batch), skip_invalid="true") or {}
        except CMCError as e:
            print(f"  batch {i // 100 + 1}: FAIL {e}")
            continue
        for sid, info in data.items():
            ca = info.get("contract_address") or []
            if sample is None and len(ca) > 1:
                sample = {"id": sid, "name": info.get("name"), "contract_address": ca[:3]}
            deployments[sid] = [{"chain": (c.get("platform") or {}).get("name"),
                                 "contract": c.get("contract_address")} for c in ca]
        print(f"  batch {i // 100 + 1}: {len(data)} tokens")
        time.sleep(0.2)

    with open(resolver.DEPLOY_CACHE, "w", encoding="utf-8") as f:
        json.dump(deployments, f)

    n_chains = Counter(len(v) for v in deployments.values())
    multi = {k: v for k, v in deployments.items() if len(v) > 1}
    chain_names = Counter(d["chain"] for v in deployments.values() for d in v if d["chain"])
    for t in tokens:  # home chains from the map too
        p = (t.get("platform") or {}).get("name")
        if p:
            chain_names[p] += 0

    addr_chains = defaultdict(set)
    for v in deployments.values():
        for d in v:
            if d["contract"] and d["chain"]:
                addr_chains[d["contract"].lower()].add(d["chain"])
    same_addr = {a: sorted(c) for a, c in addr_chains.items() if len(c) > 1}

    by_sym = defaultdict(list)
    for t in tokens:
        if t.get("listing_status") == "active":
            by_sym[(t.get("symbol") or "").lower()].append(t)
    variants = []
    for sym, ts in by_sym.items():
        if len(ts) < 2:
            continue
        marked = [t["name"] for t in ts if VARIANT_WORDS.search(t["name"] or "")]
        if marked:
            variants.append({"ticker": sym, "tokens": [t["name"] for t in ts][:8],
                             "variant_named": marked})

    by_id = {str(t["id"]): t for t in active}
    widest = sorted(multi.items(), key=lambda kv: len(kv[1]), reverse=True)[:15]
    report = {
        "tokens_scanned": len(deployments),
        "credits_used": client.credits_used,
        "on_more_than_one_chain": len(multi),
        "pct_multi_chain": round(100 * len(multi) / max(len(deployments), 1), 1),
        "chain_count_distribution": dict(sorted(n_chains.items())),
        "widest_tokens": [{"name": by_id.get(k, {}).get("name"), "chains": len(v)} for k, v in widest],
        "distinct_chain_names": len(chain_names),
        "chain_names": sorted(chain_names),
        "same_contract_on_several_chains": len(same_addr),
        "same_contract_examples": dict(list(same_addr.items())[:10]),
        "tickers_with_variant_named_tokens": len(variants),
        "variant_examples": variants[:25],
        "format_sample": sample,
    }
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, "chain_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print("\n=== CHAIN SCAN SUMMARY ===")
    for k in ("tokens_scanned", "on_more_than_one_chain", "pct_multi_chain",
              "distinct_chain_names", "same_contract_on_several_chains",
              "tickers_with_variant_named_tokens", "credits_used"):
        print(f"  {k}: {report[k]}")
    print("  widest:", ", ".join(f"{w['name']} ({w['chains']})" for w in report["widest_tokens"][:5]))
    print("  format sample saved in chain_report.json")
    print("Saved deployments_cache.json and chain_report.json")


if __name__ == "__main__":
    main()
