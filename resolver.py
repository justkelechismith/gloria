"""
Gloria's resolver: works out WHICH token a person means before anything is answered.

Why this exists (measured on CMC's own data, Dec 2026):
  - 23.4% of CMC's 7,757 active tokens share their ticker with another token.
  - 34 of the top 100 tokens have look-alikes (BTC is used by 9 tokens, DOGE by 11).
  - CMC's own "rank" can mislead: Sky's USDS (about $6.7B market cap) is ranked
    7,568 while Sperax USD (about $0.5M) is ranked 2,157. Ranking candidates by
    CMC rank would pick the wrong token, so we rank by LIVE market data instead.

Decisions it returns:
  ANSWER  - one candidate is clearly the one meant (with the reasons)
  ASK     - several plausible candidates; ask the user one sharp question
  UNKNOWN - CMC does not track a live asset matching the query; never invent a price

Inactive look-alikes are never hidden: they are listed and labelled with reasons.

Usage:
  python resolver.py USDS
  python resolver.py USDC --chain arbitrum
  python resolver.py 0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48
  python resolver.py PEPE --json
"""

import argparse
import difflib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import chains as chainlib
from cmc_client import CMCClient, CMCError

HERE = os.path.dirname(os.path.abspath(__file__))
MAP_CACHE = os.path.join(HERE, "cmc_map_all.json")
DEPLOY_CACHE = os.path.join(HERE, "deployments_cache.json")   # shared with chain_scan.py
MAP_MAX_AGE_S = 24 * 3600
LISTING_STATUSES = ("active", "inactive", "untracked")

# --- decision rules (tunable; see evaluate.py for how they perform on real data)
MCAP_DOMINANCE = 10.0    # top market cap must be >= this many times the runner-up's
VOLUME_LEAD = 1.0        # ...and lead on 24h volume by at least this factor
PAIRS_LEAD = 1.0         # ...or lead on number of trading venues by at least this factor
# When the leader's market cap is self-reported (unverified), it may still win on
# trading activity alone, but only by a wide margin on BOTH volume and venues.
ACTIVITY_VOLUME_RATIO = 10.0
# "Suspicious market cap": an unverified market-cap claim at least this many times the verified
# leader's, backed by at most this share of the leader's 24h volume.
SUSPICIOUS_CLAIM_RATIO = 10.0
SUSPICIOUS_VOLUME_SHARE = 0.01
ACTIVITY_PAIRS_RATIO = 2.0
STALE_AFTER_MIN = 60
MAX_CANDIDATES = 100     # CMC accepts up to 100 ids per quotes call

EVM_ADDR = re.compile(r"^0x[0-9a-fA-F]{40}$")
BASE58_ADDR = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
RWA_HINTS = ("tokenized", "tokenised", "(derivatives)", "xstock", "bstocks")

REASONS = {
    "no_price": "no price on CMC (no market is reporting trades for it)",
    "no_volume": "zero 24h volume (nobody traded it in the last 24 hours)",
    "inactive": "listed as inactive by CMC (CMC no longer sees live markets for it)",
    "untracked": "untracked by CMC (listed, but CMC does not collect market data for it)",
    "zero_mcap": "has a price but zero market cap (no verified circulating supply)",
    "self_reported": "market cap is self-reported by the project, not verified by CMC",
    "rwa": "tokenized real-world asset, not a native crypto token",
    "cmc_fake": "CMC itself labels this token as FAKE",
}


# ---------------------------------------------------------------- map cache

def load_map(client):
    """CMC token map (active + inactive + untracked), cached for a day. Costs 0 credits."""
    if os.path.exists(MAP_CACHE) and time.time() - os.path.getmtime(MAP_CACHE) < MAP_MAX_AGE_S:
        with open(MAP_CACHE, encoding="utf-8") as f:
            return json.load(f)
    by_id = {}
    for status in LISTING_STATUSES:          # earlier statuses win if an id repeats
        start = 1
        while True:
            try:
                page = client.get("/v1/cryptocurrency/map", listing_status=status,
                                  start=start, limit=5000) or []
            except CMCError:
                break
            for t in page:
                if t["id"] not in by_id:
                    t["listing_status"] = status
                    by_id[t["id"]] = t
            if len(page) < 5000:
                break
            start += 5000
    tokens = list(by_id.values())
    with open(MAP_CACHE, "w", encoding="utf-8") as f:
        json.dump(tokens, f)
    return tokens


# ---------------------------------------------------------------- candidates

def find_candidates(query, tokens, client):
    """Return (match_type, [(map entry, match_reason)])."""
    q = query.strip()
    if EVM_ADDR.match(q) or BASE58_ADDR.match(q):
        try:
            data = client.get("/v2/cryptocurrency/info", address=q) or {}
        except CMCError:
            # CMC answers an unknown address with a confusing slug error, so any failure = not found.
            return "address", []
        ids = {int(v["id"]) for v in data.values()} if isinstance(data, dict) else set()
        return "address", [(t, "contract address") for t in tokens if t["id"] in ids]

    if q.startswith("$") and len(q) > 1:
        # "$PEPE" is usually a cashtag for PEPE, but some tokens really use "$" in their
        # ticker. Search both and let the normal ranking decide.
        ql_lit = q.lower()
        out = [(t, "ticker") for t in tokens if (t.get("symbol") or "").lower() == ql_lit]
        seen = {t["id"] for t, _ in out}
        _, stripped = find_candidates(q[1:], tokens, client)
        out += [(t, why + " (cashtag '$' removed)") for t, why in stripped if t["id"] not in seen]
        return "ticker/name", out

    ql = q.lower()
    out, seen = [], set()
    for t in tokens:
        if (t.get("symbol") or "").lower() == ql:
            out.append((t, "ticker"))
            seen.add(t["id"])
    for t in tokens:
        if t["id"] in seen:
            continue
        if (t.get("name") or "").lower() == ql or (t.get("slug") or "") == ql.replace(" ", "-"):
            out.append((t, "name"))
    return "ticker/name", out


def suggest(query, tokens, n=5):
    """Near matches for typos or loose names, active tokens only. Suggestions, never answers."""
    keys = {}
    for t in tokens:
        if t.get("listing_status") != "active":
            continue
        for k in ((t.get("name") or "").lower(), (t.get("symbol") or "").lower()):
            if k:
                keys.setdefault(k, t)
    hits = difflib.get_close_matches(query.lower(), list(keys), n=n * 2, cutoff=0.75)
    out, seen = [], set()
    for h in hits:
        t = keys[h]
        if t["id"] not in seen:
            seen.add(t["id"])
            out.append({"name": t["name"], "symbol": t["symbol"], "id": t["id"]})
    return out[:n]


def load_deployments():
    if os.path.exists(DEPLOY_CACHE):
        with open(DEPLOY_CACHE, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    return {}


def chains_for(ids, client, cache=None):
    """Every chain each token is deployed on (CMC's map only records one 'home' chain).
    Uses the local cache first and only spends credits on tokens not cached yet."""
    cache = cache if cache is not None else load_deployments()
    missing = [i for i in ids if i not in cache]
    for start in range(0, len(missing), 100):
        batch = missing[start:start + 100]
        try:
            data = client.get("/v2/cryptocurrency/info", id=",".join(map(str, batch)),
                              skip_invalid="true") or {}
        except CMCError:
            break
        for sid, info in data.items():
            cache[int(sid)] = [{"chain": (ca.get("platform") or {}).get("name") or "unknown",
                                "contract": ca.get("contract_address")}
                               for ca in info.get("contract_address") or []]
        for i in batch:              # remember tokens with no contracts too
            cache.setdefault(i, [])
    if missing:
        try:
            with open(DEPLOY_CACHE, "w", encoding="utf-8") as f:
                json.dump({str(k): v for k, v in cache.items()}, f)
        except OSError:
            pass
    return {i: cache.get(i, []) for i in ids}


def enrich(pairs, client):
    """Attach live quote data (price, market cap, volume, venues, freshness)."""
    pairs = pairs[:MAX_CANDIDATES]
    if not pairs:
        return []
    ids = ",".join(str(t["id"]) for t, _ in pairs)
    data = client.get("/v2/cryptocurrency/quotes/latest", id=ids, skip_invalid="true") or {}
    out = []
    for t, why in pairs:
        q = data.get(str(t["id"])) or {}
        usd = (q.get("quote") or {}).get("USD") or {}
        verified_mcap = usd.get("market_cap") or 0
        self_mcap = q.get("self_reported_market_cap") or 0
        out.append({
            "id": t["id"], "name": t["name"], "symbol": t["symbol"], "slug": t["slug"],
            "matched_on": why,
            "cmc_rank": t.get("rank"),
            "listing_status": t.get("listing_status", "active"),
            "chain": (t.get("platform") or {}).get("name") or "own blockchain",
            "contract": (t.get("platform") or {}).get("token_address"),
            "price_usd": usd.get("price"),
            "market_cap_usd": verified_mcap or self_mcap or 0,
            "market_cap_verified_usd": verified_mcap or 0,
            "market_cap_claimed_usd": self_mcap or 0,
            "market_cap_self_reported": bool(self_mcap and not verified_mcap),
            "volume_24h_usd": usd.get("volume_24h") or 0,
            "market_pairs": q.get("num_market_pairs") or 0,
            "is_active": q.get("is_active", t.get("is_active")),
            "last_updated": usd.get("last_updated"),
        })
    return out


# ---------------------------------------------------------------- judgement

def minutes_old(iso):
    if not iso:
        return None
    try:
        ts = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return round((datetime.now(timezone.utc) - ts).total_seconds() / 60, 1)
    except ValueError:
        return None


def label(c):
    """Set c['status'] (LIVE/INACTIVE) and c['warnings'] (plain-language reasons)."""
    codes = []
    if c["listing_status"] == "untracked":
        codes.append("untracked")
    elif c["listing_status"] == "inactive" or c["is_active"] in (0, False):
        codes.append("inactive")
    if c["price_usd"] is None:
        codes.append("no_price")
    if not c["volume_24h_usd"]:
        codes.append("no_volume")
    dead = bool(codes)
    if c["price_usd"] and not c["market_cap_usd"]:
        codes.append("zero_mcap")
    if c["market_cap_self_reported"]:
        codes.append("self_reported")
    if any(h in c["name"].lower() for h in RWA_HINTS):
        codes.append("rwa")
    if re.search(r"\bfake\b", c["name"].lower()):
        codes.append("cmc_fake")
    c["status"] = "INACTIVE" if dead else "LIVE"
    c["warnings"] = [REASONS[k] for k in codes]
    kind = chainlib.variant_kind(c["name"], c["symbol"])
    if kind:
        c["warnings"].append(f"{kind}, not the original asset")
    if c["matched_on"] == "name":
        c["warnings"].append(f"matched on name, its ticker is {c['symbol']}")
    age = minutes_old(c["last_updated"])
    if not dead and age is not None and age > STALE_AFTER_MIN:
        c["warnings"].append(f"price is {age:.0f} minutes old")


def dominance(top, second):
    """Return (is_dominant, reasons).

    Ranking uses VERIFIED market cap only: unverified self-reported caps can be wildly
    inflated (an unverified 'EURC' claimed $57.4B against the real EURC's verified $440M). The leader must also be
    backed by trading activity (volume or venues), so one inflated number can never win.
    A leader with no verified cap can still win, but only on overwhelming activity."""
    tv, sv = top["market_cap_verified_usd"], second["market_cap_verified_usd"]
    vlead = top["volume_24h_usd"] >= VOLUME_LEAD * second["volume_24h_usd"]
    plead = top["market_pairs"] >= PAIRS_LEAD * second["market_pairs"]
    reasons = []
    if tv:
        mratio = tv / sv if sv else float("inf")
        if sv:
            reasons.append(f"verified market cap is {fmt_ratio(mratio)} the next candidate's ({second['name']})")
        else:
            reasons.append(f"the only one with a CMC-verified market cap (next: {second['name']})")
        if vlead:
            reasons.append("leads on 24h trading volume")
        if plead:
            reasons.append(f"trades on more venues ({top['market_pairs']} vs {second['market_pairs']})")
        ok = mratio >= MCAP_DOMINANCE and (vlead or plead)
        if not ok:  # say what was missing, so an ASK never reads like an answer
            if mratio < MCAP_DOMINANCE:
                reasons.append(f"but its verified cap is under {MCAP_DOMINANCE:g}x the next candidate's")
            else:
                reasons.append(
                    f"but it trails {second['name']} on both 24h volume (${top['volume_24h_usd']:,.0f} vs "
                    f"${second['volume_24h_usd']:,.0f}) and venues ({top['market_pairs']} vs "
                    f"{second['market_pairs']}), so a verified cap alone isn't enough")
        return ok, reasons

    # nobody has a verified cap: fall back to trading activity, which is harder to fake
    vratio = top["volume_24h_usd"] / second["volume_24h_usd"] if second["volume_24h_usd"] else float("inf")
    pratio = top["market_pairs"] / second["market_pairs"] if second["market_pairs"] else float("inf")
    reasons.append("no candidate has a CMC-verified market cap")
    if vratio >= ACTIVITY_VOLUME_RATIO and pratio >= ACTIVITY_PAIRS_RATIO:
        return True, reasons + [f"chosen on trading activity: volume {fmt_ratio(vratio)} and venues "
                                f"{fmt_ratio(pratio)} the next candidate's"]
    return False, reasons + ["and trading activity doesn't clearly separate them either"]


def fmt_ratio(x):
    if x == float("inf"):
        return "infinitely"
    return f"{x:,.0f}x" if x >= 100 else f"{x:,.1f}x"


def resolve(query, chain=None, client=None, tokens=None):
    client = client or CMCClient()
    query = query or ""
    if not query.strip():
        return finish({"query": query, "chain_filter": chain, "match_type": None,
                       "candidates_found": 0, "decision": "UNKNOWN", "input_error": True,
                       "message": "Empty query: give a ticker, a token name or a contract address."},
                      client)
    qshow = query.strip() if len(query.strip()) <= 60 else query.strip()[:57] + "..."
    tokens = tokens if tokens is not None else load_map(client)
    match_type, pairs = find_candidates(query, tokens, client)
    result = {"query": query, "chain_filter": chain, "match_type": match_type}

    deployments = {}
    chain_name = None
    if chain:
        cache = load_deployments()
        status, value = chainlib.resolve_chain(chain, chainlib.known_chain_names(tokens, cache))
        if status == "ambiguous":
            result.update(candidates_found=len(pairs), decision="ASK",
                          question=f"'{chain}' could mean several chains on CMC. Which one?",
                          why_asking=["chain name is ambiguous"],
                          options=[{"name": n, "symbol": "", "id": None, "chain": n,
                                    "status": "CHAIN", "market_cap_usd": 0, "volume_24h_usd": 0,
                                    "market_pairs": 0, "warnings": []} for n in value],
                          inactive=[])
            return finish(result, client)
        if status == "unknown":
            result.update(candidates_found=0, decision="UNKNOWN",
                          message=f"'{chain}' doesn't match any chain name CMC uses.",
                          did_you_mean=[{"name": n, "symbol": "chain", "id": None} for n in value],
                          inactive=[])
            return finish(result, client)
        chain_name = value
        result["chain_resolved"] = chain_name
        if pairs:
            deployments = chains_for([t["id"] for t, _ in pairs[:MAX_CANDIDATES]], client, cache)
            before = pairs
            kept = []
            for t, why in pairs:
                home = (t.get("platform") or {}).get("name")
                on_chain = home == chain_name or any(
                    d["chain"] == chain_name for d in deployments.get(t["id"], []))
                if on_chain:
                    kept.append((t, why))
            pairs = kept
            if not kept:
                # The token exists, just not on that chain. Say where it IS, so the agent
                # doesn't tell the user "not listed" about a famous token.
                live = sorted((t for t, _ in before if t.get("listing_status") == "active"),
                              key=lambda t: t.get("rank") or 10**9)[:3]
                elsewhere = []
                for t in live:
                    names = []
                    home = (t.get("platform") or {}).get("name")
                    for n in ([home] if home else []) + [d["chain"] for d in deployments.get(t["id"], [])]:
                        if n and n not in names:
                            names.append(n)
                    elsewhere.append({"name": t["name"], "symbol": t["symbol"], "id": t["id"],
                                      "chains": names[:12] or ["own blockchain"],
                                      "chains_total": len(names) or 1})
                if elsewhere:
                    result["exists_on_other_chains"] = elsewhere

    result["candidates_found"] = len(pairs)
    if not pairs:
        looks_like_name = " " in query.strip() or len(query.strip()) > 12
        elsewhere = result.get("exists_on_other_chains")
        if match_type == "address":
            msg = f"CoinMarketCap does not track the contract {qshow}."
        elif elsewhere:
            e = elsewhere[0]
            more = f" (+{e['chains_total'] - len(e['chains'])} more)" if e["chains_total"] > len(e["chains"]) else ""
            msg = (f"{e['name']} ({e['symbol']}, CMC id {e['id']}) exists on CoinMarketCap, but CMC "
                   f"lists no deployment of it on {chain_name}. CMC lists it on: "
                   + ", ".join(e["chains"]) + more + f". A token called '{qshow}' on "
                   f"{chain_name} is not verified by CMC as the real one; do not quote it a price.")
        elif looks_like_name:
            msg = (f"No CoinMarketCap token has the exact name or ticker '{qshow}'"
                   + (f" on {chain_name}" if chain_name else "") + ". If this is a nickname "
                   "or description (e.g. 'Sky Dollar' for USDS), retry with the token's ticker.")
        else:
            msg = (f"CoinMarketCap does not list a token with the ticker or name '{qshow}'"
                   + (f" on {chain_name}" if chain_name else "")
                   + ". Any price quoted elsewhere is unverified by CMC."
                   + (" (CMC may simply not list this deployment; if you have the contract "
                      "address, check it directly.)" if chain_name else ""))
        exact = query.strip().lower().lstrip("$")
        dym = [] if match_type == "address" else [
            d for d in suggest(query, tokens) if (d.get("symbol") or "").lower() != exact]
        result.update(decision="UNKNOWN", message=msg, did_you_mean=[] if elsewhere else dym)
        return finish(result, client)

    enriched = enrich(pairs, client)
    if match_type == "address":
        addr = query.strip().lower()
        deps = chains_for([c["id"] for c in enriched], client)
        for c in enriched:
            hits = [d for d in deps.get(c["id"], []) if (d["contract"] or "").lower() == addr]
            if hits:
                c["address_chains"] = [d["chain"] for d in hits]
                c["contract"] = hits[0]["contract"]
                # Same address on several chains: don't pick one silently.
                c["chain"] = hits[0]["chain"] if len(hits) == 1 else \
                    " or ".join(c["address_chains"]) + " (same address on each; ask which)"
            elif (c.get("contract") or "").lower() != addr:
                c["address_chains"] = []
    for c in enriched:
        label(c)
        if c.get("address_chains") and len(c["address_chains"]) > 1:
            c["warnings"].append("this exact address is used on " + ", ".join(c["address_chains"])
                                 + "; confirm which chain you are on")
        if chain_name:
            for d in deployments.get(c["id"], []):
                if d["chain"] == chain_name:
                    c["chain"], c["contract"] = d["chain"], d["contract"]
                    c["warnings"].extend(chainlib.deployment_notes(d["chain"], d["contract"]))
                    break

    alive = sorted((c for c in enriched if c["status"] == "LIVE"),
                   key=lambda c: (c["market_cap_verified_usd"] > 0, c["market_cap_verified_usd"],
                                  c["volume_24h_usd"], c["market_pairs"]), reverse=True)
    result["inactive"] = [summary(c) for c in enriched if c["status"] == "INACTIVE"]

    if alive:
        ref = alive[0]["symbol"]
        for c in alive[1:]:
            if c["symbol"] != ref and c["symbol"].lower() == ref.lower():
                c["warnings"].append(f"ticker spelled '{c['symbol']}', not '{ref}'")
        lead = alive[0]
        lead_v = lead["market_cap_verified_usd"]
        for c in alive[1:] + [c for c in enriched if c["status"] == "INACTIVE"]:
            claim = c["market_cap_claimed_usd"]
            if not (lead_v and not c["market_cap_verified_usd"] and claim > lead_v):
                continue
            # Two tiers. We can't know intent, and dormant but legitimate projects can also
            # show stale claims, so nothing here is called an impostor (only CMC's own
            # "[Fake]" label says that). "Suspicious" needs an extreme mismatch:
            # a claim 10x the verified leader's cap on under 1% of its trading volume.
            extreme = claim >= SUSPICIOUS_CLAIM_RATIO * lead_v and \
                c["volume_24h_usd"] <= SUSPICIOUS_VOLUME_SHARE * lead["volume_24h_usd"]
            detail = (f"claims a ${claim:,.0f} market cap (self-reported, not verified by CMC), "
                      f"larger than {lead['name']}'s verified ${lead_v:,.0f}, on "
                      f"${c['volume_24h_usd']:,.0f} of 24h volume")
            if extreme:
                c["warnings"].append("SUSPICIOUS MARKET CAP: " + detail)
                result["suspicious_claim"] = True
            else:
                c["warnings"].append("unverified market-cap claim: " + detail)
        ranked = [c for c in alive if c["cmc_rank"]]
        if len(ranked) > 1 and lead_v:
            by_rank = min(ranked, key=lambda c: c["cmc_rank"])
            if by_rank["id"] != alive[0]["id"]:
                result["rank_anomaly"] = (
                    f"CMC rank points to {by_rank['name']} (rank {by_rank['cmc_rank']}), but live "
                    f"market data points to {alive[0]['name']} (rank {alive[0]['cmc_rank']}). "
                    "Ranked by live market data instead.")

    if not alive:
        result.update(decision="UNKNOWN",
                      message=(f"CMC lists {len(enriched)} token(s) matching '{qshow}', but all are "
                               "INACTIVE, so there is no live price to give."))
        return finish(result, client)

    top = alive[0]
    if len(alive) == 1:
        n_in = len(result["inactive"])
        result.update(decision="ANSWER", answer=top,
                      why=[f"only live candidate ({n_in} inactive look-alike(s) listed)"
                           if n_in else "only candidate"])
        return finish(result, client, tokens)

    ok, reasons = dominance(top, alive[1])
    if ok:
        result.update(decision="ANSWER", answer=top,
                      why=reasons + [f"{len(alive) - 1} other live token(s) share this name or ticker"],
                      others=[summary(c) for c in alive[1:]])
        return finish(result, client, tokens)

    result.update(decision="ASK",
                  question=(f"'{qshow}' matches {len(alive)} live tokens and none clearly "
                            "dominates. Which one do you mean?"),
                  why_asking=reasons,
                  options=[summary(c) for c in alive])
    return finish(result, client)


def summary(c):
    return {"name": c["name"], "symbol": c["symbol"], "id": c["id"], "chain": c["chain"],
            "contract": c.get("contract"), "status": c["status"],
            "market_cap_usd": round(c["market_cap_usd"]),
            "market_cap_verified_usd": round(c.get("market_cap_verified_usd") or 0),
            "market_cap_claimed_usd": round(c.get("market_cap_claimed_usd") or 0),
            "volume_24h_usd": round(c["volume_24h_usd"]),
            "market_pairs": c["market_pairs"], "warnings": c["warnings"]}


INACTIVE_SHOW = 8     # agents read every byte we return; 60 dead look-alikes is noise
LIVE_SHOW = 15


def _reason(w):
    return w.split(" (")[0].split(":")[0]


def _cap_lists(result):
    """Keep outputs readable: show the most telling entries and count the rest by reason."""
    inactive = result.get("inactive") or []
    if len(inactive) > INACTIVE_SHOW:
        counts = {}
        for o in inactive:
            for w in o["warnings"]:
                counts[_reason(w)] = counts.get(_reason(w), 0) + 1
        # Never hide a red flag: CMC's own [Fake] label and SUSPICIOUS claims always stay
        # (even past the cap), then anything still trading, then the most-listed.
        def flagged(o):
            return any("FAKE" in w or w.startswith("SUSPICIOUS") for w in o["warnings"])
        ordered = sorted(inactive, key=lambda o: (
            not flagged(o), -o["volume_24h_usd"], -o["market_pairs"]))
        keep = max(INACTIVE_SHOW, sum(1 for o in inactive if flagged(o)))
        result["inactive"] = ordered[:keep]
        result["inactive_total"] = len(inactive)
        result["inactive_omitted"] = len(inactive) - keep
        result["inactive_reason_counts"] = dict(sorted(counts.items(), key=lambda kv: -kv[1]))
    for key in ("others", "options"):
        items = result.get(key) or []
        if len(items) > LIVE_SHOW:
            result[key] = items[:LIVE_SHOW]
            result[key + "_omitted"] = len(items) - LIVE_SHOW


def finish(result, client, tokens=None):
    if result.get("decision") == "ANSWER" and tokens is not None:
        same_ticker = {o["id"] for o in result.get("others") or []}
        same_ticker |= {o["id"] for o in result.get("inactive") or []}
        kw = dict(chain=result.get("chain_resolved"), exclude_ids=same_ticker, limit=50)
        first = chainlib.related_variants(result["answer"], tokens, **kw)
        deps = load_deployments()
        if result.get("chain_resolved") and first:
            # fetch chain lists for copies not cached yet (at most one extra call)
            deps.update(chains_for([v["id"] for v in first], client, deps))
        kw["limit"] = 8
        result["related_variants"] = chainlib.related_variants(
            result["answer"], tokens, deployments=deps, **kw)
    _cap_lists(result)
    result["evidence"] = {
        "source": "CoinMarketCap Pro API",
        "api_calls": sorted(set(p for p, _ in client.calls)),
        "credits_used": client.credits_used,
        "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }
    return result


# ---------------------------------------------------------------- CLI

SHOW_MAX = 6


def fmt_money(x):
    if not x:
        return "n/a"
    return f"${x:,.0f}" if x >= 1 else f"${x:,.8f}".rstrip("0")


def fmt_cap(o):
    if o.get("market_cap_verified_usd"):
        return f"mcap {fmt_money(o['market_cap_verified_usd'])}"
    if o.get("market_cap_claimed_usd"):
        return f"claimed mcap {fmt_money(o['market_cap_claimed_usd'])} (UNVERIFIED)"
    return "mcap n/a"


def short(warnings):
    """First clause of each warning, for compact one-line display."""
    return "; ".join(w.split(" (")[0] for w in warnings)


def print_human(r):
    line = "-" * 70
    print(line)
    chain_txt = ""
    if r["chain_filter"]:
        chain_txt = f"  (chain: {r['chain_filter']}"
        if r.get("chain_resolved") and r["chain_resolved"] != r["chain_filter"]:
            chain_txt += f" -> CMC '{r['chain_resolved']}'"
        chain_txt += ")"
    print(f"Query: {r['query']}{chain_txt}")
    print(f"Candidates found: {r['candidates_found']}  |  DECISION: {r['decision']}")
    print(line)
    if r["decision"] == "ANSWER":
        a = r["answer"]
        print(f"{a['name']} ({a['symbol']})  | CMC id {a['id']} | {a['chain']}")
        if a["contract"]:
            print(f"Contract: {a['contract']}")
        print(f"Price: {fmt_money(a['price_usd'])} | Market cap: {fmt_money(a['market_cap_usd'])} | "
              f"Volume 24h: {fmt_money(a['volume_24h_usd'])} | Venues: {a['market_pairs']}")
        print(f"Data age: {minutes_old(a['last_updated'])} min")
        print("Why this one:")
        for w in r["why"]:
            print(f"  - {w}")
        if a["warnings"]:
            print("Warnings: " + "; ".join(a["warnings"]))
        others = r.get("others") or []
        if others:
            print(f"Other LIVE tokens with this name/ticker ({len(others)}):")
            for o in others[:SHOW_MAX]:
                tag = f" [{short(o['warnings'])}]" if o["warnings"] else ""
                print(f"  - {o['name']} ({o['symbol']}) on {o['chain']}, {fmt_cap(o)}{tag}")
            if len(others) > SHOW_MAX:
                print(f"  ...and {len(others) - SHOW_MAX} more (use --json for all)")
    elif r["decision"] == "ASK":
        print(r["question"])
        print("Why I'm asking: " + "; ".join(r["why_asking"]))
        for i, o in enumerate(r["options"][:SHOW_MAX], 1):
            tag = f" [{short(o['warnings'])}]" if o["warnings"] else ""
            print(f"  {i}. {o['name']} ({o['symbol']}) on {o['chain']} - {fmt_cap(o)}, "
                  f"vol {fmt_money(o['volume_24h_usd'])}, venues {o['market_pairs']}{tag}")
        if len(r["options"]) > SHOW_MAX:
            print(f"  ...and {len(r['options']) - SHOW_MAX} more (use --json for all)")
    else:
        print(r["message"])
        if r.get("did_you_mean"):
            if all(d.get("symbol") == "chain" for d in r["did_you_mean"]):
                print("Similar chain names on CMC: " + ", ".join(d["name"] for d in r["did_you_mean"]))
            else:
                print("Similar names on CMC (NOT the same asset, check before using): "
                      + ", ".join(f"{d['name']} ({d['symbol']})" for d in r["did_you_mean"]))
    rv = r.get("related_variants") or []
    if rv:
        print(f"Likely related copies with a DIFFERENT ticker ({len(rv)}) - separate assets:")
        for v in rv[:SHOW_MAX]:
            st = "" if v["listing_status"] == "active" else f" [{v['listing_status'].upper()}]"
            here = "  <- ALSO ON THIS CHAIN" if v.get("also_on_asked_chain") else ""
            more = f" (+{v['chains_total'] - 1} other chains)" if v.get("chains_total", 1) > 1 else ""
            print(f"  - {v['name']} ({v['symbol']}) on {v['chain']}{more}: {v['kind']}{st}{here}")
        if len(rv) > SHOW_MAX:
            print(f"  ...and {len(rv) - SHOW_MAX} more (use --json for all)")
    if r.get("rank_anomaly"):
        print(f"Note: {r['rank_anomaly']}")
    inactive = r.get("inactive") or []
    if inactive:
        total = r.get("inactive_total", len(inactive))
        print(f"INACTIVE look-alikes ({total}) - shown, not hidden:")
        for x in inactive[:SHOW_MAX]:
            print(f"  - [INACTIVE] {x['name']} ({x['symbol']}) on {x['chain']}, id {x['id']}: {short(x['warnings'])}")
        if total > SHOW_MAX:
            print(f"  ...and {total - SHOW_MAX} more inactive")
        if r.get("inactive_reason_counts"):
            print("  reasons across all of them: " + ", ".join(
                f"{k} x{v}" for k, v in r["inactive_reason_counts"].items()))
    for e in r.get("exists_on_other_chains") or []:
        print(f"  {e['name']} ({e['symbol']}) is on: {', '.join(e['chains'])}")
    ev = r["evidence"]
    print(line)
    print(f"Evidence: {ev['source']} | calls: {', '.join(ev['api_calls']) or 'cache only'} | "
          f"credits: {ev['credits_used']} | checked {ev['checked_at_utc']} UTC")


def main():
    ap = argparse.ArgumentParser(description="Work out which token a query means.")
    ap.add_argument("query")
    ap.add_argument("--chain", help="optional chain filter, e.g. arbitrum, ethereum, solana")
    ap.add_argument("--json", action="store_true", help="print the full decision as JSON")
    args = ap.parse_args()
    try:
        r = resolve(args.query, args.chain)
    except (CMCError, RuntimeError) as e:
        sys.exit(f"Error: {e}")
    if args.json:
        print(json.dumps(r, indent=2, default=str))
    else:
        print_human(r)


if __name__ == "__main__":
    main()
