"""
Tokenized-asset wrapper comparison: one real-world asset, every token that wraps it.

Built on what CMC's RWA data actually showed (Dec 2026):
  - 9 different tokens wrap Nvidia stock, from different issuers; 10 wrap Tesla.
  - Several wrappers of one stock share the SAME ticker (Robinhood, Hyperliquid and a
    "Derivatives" entry are all "TSLA").
  - Some wrappers have no price, market cap or volume at all (Dinari).
  - "Derivatives" entries have a price but zero market cap and zero volume.
  - Gold wrappers are not all quoted in the same unit: XAUt and PAXG trade near the price
    of one troy ounce, while Comtech Gold (CGO) and VNX Gold trade near 1/31.1 of that,
    i.e. about one gram. A naive comparison reports a 3,000% "spread".
  - A wrapper with no trades can carry a stale price far from the rest (Hyperliquid TSLA
    at ~3.9x the live wrappers).
  - CMC lists where the real asset trades (tradfi_markets) but NOT its price, so this tool
    compares wrappers with each other, never with a price it doesn't have.
  - The endpoint looks assets up by ticker. A slug such as "tesla" returned
    "Missing required parameter", so names are mapped to tickers through CMC's own
    "<Name> (Derivatives)" listings, which carry the underlying ticker.
"""

from datetime import datetime, timezone
from statistics import median

from cmc_client import CMCError

ENDPOINT = "/v5/real-world-assets/quotes/latest"

GRAMS_PER_TROY_OUNCE = 31.1035
UNIT_TOLERANCE = 0.05      # within 5% of the gram/ounce ratio counts as a unit mismatch
                           # (a stale "Silver (Grams)" price sat 3.5% off the exact ratio)
OUTLIER_GAP = 0.25         # a live wrapper more than 25% from the others is not compared
MAX_NAME_TICKERS = 3


def _minutes_old(iso):
    try:
        ts = datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
        return round((datetime.now(timezone.utc) - ts).total_seconds() / 60, 1)
    except (ValueError, TypeError):
        return None


def name_to_tickers(asset, tokens_map):
    """Map a name like 'tesla' to underlying tickers via CMC's '<Name> (Derivatives)' entries."""
    q = " ".join(asset.lower().split())
    if not q or not tokens_map:
        return []
    hits = []
    for t in tokens_map:
        name = (t.get("name") or "")
        if not name.endswith("(Derivatives)"):
            continue
        base = name[: -len("(Derivatives)")].strip().lower().replace(",", "")
        words = base.split()
        if base == q or base.startswith(q + " ") or q in words:
            sym = (t.get("symbol") or "").upper()
            if sym and sym not in hits:
                hits.append(sym)
    return hits[:MAX_NAME_TICKERS]


def fetch_assets(asset, client, tokens_map=None):
    """Ticker first; then tickers found through CMC's derivatives names; then slug."""
    raw = asset.strip()
    tries = [("symbol", raw.upper())]
    tries += [("symbol", s) for s in name_to_tickers(raw, tokens_map) if s != raw.upper()]
    tries.append(("slug", raw.lower().replace(" ", "-")))
    found, seen, how = [], set(), None
    for param, value in tries:
        try:
            data = client.get(ENDPOINT, **{param: value}) or {}
        except CMCError:
            continue
        for a in data.get("rwa_assets") or []:
            if a.get("rwa_id") not in seen:
                seen.add(a.get("rwa_id"))
                found.append(a)
                how = how or ("symbol" if value == raw.upper() else
                              f"name -> ticker {value}" if param == "symbol" else param)
        if found and value == raw.upper():
            break  # an exact ticker hit is the user's intent; don't add name guesses
    return found, how


def _unit_note(price, ref, name=""):
    """Return a note if price looks like the same asset quoted per gram vs per troy ounce."""
    if not price or not ref:
        return None
    named = "gram" in (name or "").lower()
    for ratio, text in ((ref / price, "about 1/31.1 of"), (price / ref, "about 31.1x")):
        if abs(ratio / GRAMS_PER_TROY_OUNCE - 1) <= UNIT_TOLERANCE or (named and ratio > 20):
            source = ("its name says grams" if named else
                      "Gloria's inference from the ratio, not a CMC field")
            return (f"price is {text} the other wrappers': likely quoted per gram while they "
                    f"are per troy ounce ({source}); excluded from the price comparison")
    return None


def analyse_asset(a, tokens_map=None):
    toks = a.get("tokens") or []
    priced = [t for t in toks if t.get("price") and t.get("volume_24h")]

    # Median over live wrappers, then drop unit mismatches / outliers and recompute.
    mid0 = median(t["price"] for t in priced) if priced else None
    comparable = [t for t in priced if not _unit_note(t["price"], mid0, t.get("name"))
                  and abs(t["price"] - mid0) / mid0 <= OUTLIER_GAP] if mid0 else []
    mid = median(t["price"] for t in comparable) if comparable else mid0

    sym_count = {}
    for t in toks:
        sym_count[t.get("symbol")] = sym_count.get(t.get("symbol"), 0) + 1

    crypto_by_sym = {}
    for t in tokens_map or []:
        if t.get("listing_status") == "active":
            crypto_by_sym.setdefault((t.get("symbol") or "").lower(), []).append(t)

    rows = []
    for t in toks:
        flags = []
        sym = t.get("symbol") or ""
        price, mcap, vol = t.get("price"), t.get("market_cap"), t.get("volume_24h")
        if price is None:
            flags.append("no price on CMC (no market is reporting trades)")
        if price is not None and not mcap:
            flags.append("zero market cap (no verified supply)")
        if price is not None and not vol:
            flags.append("zero 24h volume (nobody traded it in the last 24 hours)")
        if "derivative" in ((t.get("name") or "") + (t.get("issuer_name") or "")).lower():
            flags.append("listed by CMC under Derivatives: typically price exposure only, not a share held in custody")
        if sym and sym_count.get(t.get("symbol"), 0) > 1:
            flags.append(f"ticker '{sym}' is shared with another wrapper of this same asset")
        others = [c for c in crypto_by_sym.get(sym.lower(), []) if c["id"] != t.get("crypto_id")] if sym else []
        if others:
            flags.append(f"ticker '{sym}' is also used by {len(others)} other active "
                         f"token(s) on CMC, e.g. {others[0]['name']}")

        unit = _unit_note(price, mid, t.get("name"))
        if unit:
            flags.append(unit)
        elif price and mid and abs(price - mid) / mid > OUTLIER_GAP:
            off = round(100 * (price - mid) / mid)
            if t in priced:
                flags.append(f"price is {off:+}% from the other live wrappers: possibly a broken "
                             "market or a different product; excluded from the price comparison")
            else:
                flags.append(f"stale price: ${price:,.2f} is {off:+}% from the live wrappers and "
                             "nobody traded it in 24h; do not use it")

        is_comparable = t in comparable
        gap = round(100 * (price - mid) / mid, 2) if (is_comparable and mid) else None
        rows.append({
            "token": t.get("name"), "ticker": sym or None, "cmc_id": t.get("crypto_id"),
            "issuer": t.get("issuer_name"), "price_usd": price, "market_cap_usd": mcap or 0,
            "volume_24h_usd": vol or 0, "gap_vs_median_pct": gap,
            "status": "LIVE" if t in priced else "NOT TRADING",
            "price_comparable": is_comparable,
            "flags": flags,
        })
    rows.sort(key=lambda r: (r["status"] != "LIVE", -(r["volume_24h_usd"] or 0)))

    live = [r for r in rows if r["status"] == "LIVE"]
    comp = [r for r in live if r["price_comparable"]]
    summary = {}
    if live:
        deepest = max(live, key=lambda r: r["volume_24h_usd"])
        summary = {
            "live_wrappers": len(live), "not_trading": len(rows) - len(live),
            "median_price_usd": round(mid, 4) if mid else None,
            "most_traded": f"{deepest['token']} (${deepest['volume_24h_usd']:,.0f} in 24h)",
            "volume_share_of_most_traded_pct": round(
                100 * deepest["volume_24h_usd"] / max(sum(r["volume_24h_usd"] for r in live), 1), 1),
        }
        if len(comp) == 1:
            summary["price_comparison"] = (f"only one wrapper ({comp[0]['token']}) is live and comparable, "
                                           "so there is no spread to report")
        if len(comp) >= 2:
            cheap = min(comp, key=lambda r: r["price_usd"])
            dear = max(comp, key=lambda r: r["price_usd"])
            summary.update({
                "cheapest": f"{cheap['token']} at ${cheap['price_usd']:,.2f}",
                "most_expensive": f"{dear['token']} at ${dear['price_usd']:,.2f}",
                "spread_pct": round(100 * (dear["price_usd"] - cheap["price_usd"]) / cheap["price_usd"], 2),
                "compared_wrappers": len(comp),
            })
        excluded = [r["token"] for r in live if not r["price_comparable"]]
        if excluded:
            summary["excluded_from_price_comparison"] = excluded

    kind = (a.get("asset_type") or "asset").lower()
    return {
        "asset": a.get("name"), "asset_ticker": a.get("symbol"), "asset_type": a.get("asset_type"),
        "rwa_id": a.get("rwa_id"),
        "wrappers_total": len(rows), "summary": summary, "wrappers": rows,
        "real_asset_trades_on": [(m.get("exchange") or {}).get("name")
                                 for m in a.get("tradfi_markets") or [] if isinstance(m, dict)],
        "cmc_average_tokenized_price": a.get("average_tokenized_price"),
        "data_age_min": _minutes_old(a.get("last_updated")),
        "important": (f"CMC does not provide the real {kind}'s price, so wrappers are compared "
                      "with each other only. Wrappers can be different legal products "
                      "(derivatives, debt securities, custodial holdings) and may be quoted in "
                      "different units; same ticker does not mean same thing."),
    }


def compare_wrappers(asset, client, tokens_map=None):
    if not (asset or "").strip():
        return {"query": asset, "decision": "UNKNOWN", "input_error": True,
                "message": "Empty query: give the asset's ticker, e.g. NVDA, TSLA, SPY or GOLD."}
    assets, matched_by = fetch_assets(asset, client, tokens_map)
    if not assets:
        return {"query": asset, "decision": "UNKNOWN",
                "message": (f"CMC's real-world-asset data has nothing matching '{asset}'. "
                            "CMC looks these up by ticker, so retry with the asset's ticker "
                            "(e.g. TSLA, not 'tesla').")}
    results = [analyse_asset(a, tokens_map) for a in assets]
    return {"query": asset, "matched_by": matched_by, "decision": "ANSWER" if len(results) == 1 else "ASK",
            "assets": results,
            "evidence": {"source": "CoinMarketCap Pro API", "endpoint": ENDPOINT,
                         "credits_used": client.credits_used,
                         "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")}}
