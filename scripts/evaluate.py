"""
Evaluate the resolver's decision rules on EVERY shared ticker in CMC's active list.

Two modes:
  python scripts/evaluate.py              live run; records every API response to results/eval_snapshot.json
  python scripts/evaluate.py --replay     re-runs the CURRENT rules on the recorded snapshot (0 credits)

Why replay matters: live market data moves between runs, so comparing two live runs mixes
"the rules changed" with "the market changed". Replaying one snapshot isolates the rule change.

Out: results/eval_report.json (or results/eval_report_replay.json) and a printed summary.
"""

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RESULTS = os.path.join(ROOT, "results")
from collections import Counter, defaultdict

import resolver
from cmc_client import CMCClient, CMCError

SNAPSHOT = os.path.join(RESULTS, "eval_snapshot.json")


def _key(path, params):
    return path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))


class RecordingClient:
    """Wraps the real client and stores every response for later replay."""
    def __init__(self, inner):
        self.inner, self.store = inner, {}

    @property
    def credits_used(self):
        return self.inner.credits_used

    @property
    def calls(self):
        return self.inner.calls

    def get(self, path, **params):
        data = self.inner.get(path, **params)
        self.store[_key(path, params)] = data
        return data


class ReplayClient:
    """Serves recorded responses; spends no credits."""
    def __init__(self, store):
        self.store, self.credits_used, self.calls = store, 0, []

    def get(self, path, **params):
        self.calls.append((path, 0))
        k = _key(path, params)
        if k not in self.store:
            raise CMCError(None, "not in snapshot", path)
        return self.store[k]


def load_cached_map():
    with open(resolver.MAP_CACHE, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true",
                    help="use eval_snapshot.json instead of the live API (0 credits)")
    args = ap.parse_args()

    if args.replay:
        with open(SNAPSHOT, encoding="utf-8") as f:
            snap = json.load(f)
        client = ReplayClient(snap["responses"])
        tokens = load_cached_map()
        print(f"Replaying snapshot recorded at {snap['recorded_at_utc']} UTC (0 credits)")
    else:
        client = RecordingClient(CMCClient())
        tokens = resolver.load_map(client.inner)

    by_sym = defaultdict(list)
    for t in tokens:
        if t.get("listing_status") == "active" and t.get("symbol"):
            by_sym[t["symbol"].lower()].append(t)
    shared = sorted(s for s, ts in by_sym.items() if len(ts) > 1)
    print(f"Shared tickers among active tokens: {len(shared)}")

    rows, counts, errors = [], Counter(), 0
    started = time.time()
    interrupted = False
    try:
        _loop(shared, client, tokens, rows, counts, args, started)
    except KeyboardInterrupt:
        interrupted = True
        print(f"\nInterrupted after {len(rows)} tickers - saving partial results.")
    errors = sum(1 for r in rows if r.get("error"))
    rows = [r for r in rows if not r.get("error")]
    _save(args, client, shared, rows, counts, errors, interrupted)


def _loop(shared, client, tokens, rows, counts, args, started):
    for i, sym in enumerate(shared, 1):
        try:
            r = resolver.resolve(sym, client=client, tokens=tokens)
        except CMCError as e:
            rows.append({"ticker": sym, "error": str(e)})
            print(f"  error on {sym}: {e}")
            continue
        d = r["decision"]
        counts[d] += 1
        row = {"ticker": sym, "decision": d, "candidates": r["candidates_found"],
               "inactive": r.get("inactive_total", len(r.get("inactive") or []))}
        if d == "ANSWER":
            row["answer"] = r["answer"]["name"]
            row["why"] = r["why"]
        if d == "ASK":
            row["options"] = [f"{o['name']} ({o['chain']}) mcap {o['market_cap_usd']:,}"
                              for o in r["options"][:4]]
            row["why_asking"] = r["why_asking"]
        if r.get("rank_anomaly"):
            row["rank_anomaly"] = r["rank_anomaly"]
        if r.get("suspicious_claim"):
            row["suspicious_claim"] = True
            row["suspicious"] = [f"{o['name']} claims {o['market_cap_claimed_usd']:,}"
                                 for o in (r.get("others") or r.get("options") or []) + (r.get("inactive") or [])
                                 if any("SUSPICIOUS" in w for w in o["warnings"])]
        rows.append(row)
        if i % 50 == 0:
            rate = (time.time() - started) / i
            print(f"  ...{i}/{len(shared)}  (about {rate * (len(shared) - i) / 60:.1f} min left)")
        if not args.replay:
            time.sleep(0.12)  # stay well under 600 requests/minute


def _save(args, client, shared, rows, counts, errors, interrupted):
    if not args.replay:
        with open(SNAPSHOT, "w", encoding="utf-8") as f:
            json.dump({"recorded_at_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
                       "responses": client.store}, f)

    anomalies = [r for r in rows if r.get("rank_anomaly")]
    activity = [r for r in rows if any("chosen on trading activity" in w for w in r.get("why", []))]
    suspicious = [r for r in rows if r.get("suspicious_claim")]
    report = {"mode": "replay" if args.replay else "live", "complete": not interrupted,
              "shared_tickers": len(shared), "decisions": dict(counts), "errors": errors,
              "rank_anomalies": len(anomalies), "answers_via_activity_rule": len(activity),
              "tickers_with_suspicious_claims": len(suspicious), "suspicious_cases": suspicious,
              "credits_used": client.credits_used,
              "asks": [r for r in rows if r["decision"] == "ASK"],
              "rank_anomaly_cases": anomalies, "all": rows}
    os.makedirs(RESULTS, exist_ok=True)
    out = os.path.join(RESULTS, "eval_report_replay.json" if args.replay else "eval_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print("\n=== EVALUATION SUMMARY ===")
    print(f"Mode: {report['mode']} | tickers evaluated: {len(rows)} of {len(shared)}"
          f"{'' if not interrupted else ' (PARTIAL)'} | errors: {errors}")
    for k in ("ANSWER", "ASK", "UNKNOWN"):
        n = counts.get(k, 0)
        print(f"  {k:<8} {n:>4}  ({100 * n / max(len(rows), 1):.1f}%)")
    print(f"Rank vs live-data disagreements: {len(anomalies)}")
    print(f"Answers decided on trading activity (no verified cap): {len(activity)}")
    print(f"Tickers with a suspicious unverified market cap (10x+ claim, <1% volume): {len(suspicious)}")
    print(f"Credits used: {client.credits_used}")
    print(f"Saved {out}" + ("" if args.replay else f" and {SNAPSHOT}"))


if __name__ == "__main__":
    main()
