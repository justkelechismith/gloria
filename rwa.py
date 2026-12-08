"""
Tokenized-stock wrapper comparison: one real-world asset, every token that wraps it.

Built on what CMC's RWA data actually showed (Nvidia, Dec 2026):
  - 9 different tokens wrap Nvidia stock, from different issuers.
  - Two of them use the SAME ticker "NVDA" (a derivatives entry and Robinhood's token).
  - One wrapper (Dinari) has no price, market cap or volume at all.
  - The "Derivatives" entry has a price but zero market cap and zero volume.
  - Weekend prices across wrappers spread about 1%.
  - CMC lists where the real stock trades (tradfi_markets) but NOT its price, so this tool
    compares wrappers with each other, never with a stock price it doesn't have.
"""

from datetime import datetime, timezone
from statistics import median

from cmc_client import CMCError

ENDPOINT = "/v5/real-world-assets/quotes/latest"


def _minutes_old(iso):
    try:
        ts = datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
        return round((datetime.now(timezone.utc) - ts).total_seconds() / 60, 1)
    except ValueError:
        return None


def fetch_assets(asset, client):
    """Try the asset as a ticker first, then as a slug (e.g. 'nvidia')."""
    tries = [("symbol", asset.strip().upper()), ("slug", asset.strip().lower().replace(" ", "-"))]
    last_error = None
    for param, value in tries:
        try:
            data = client.get(ENDPOINT, **{param: value}) or {}
        except CMCError as e:
            last_error = e
            continue
        assets = data.get("rwa_assets") or []
        if assets:
            return assets, param, None
    return [], None, last_error


def analyse_asset(a, tokens_map=None):
    toks = a.get("tokens") or []
    priced = [t for t in toks if t.get("price") and t.get("volume_24h")]
    mid = median(t["price"] for t in priced) if priced else None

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
        price, mcap, vol = t.get("price"), t.get("market_cap"), t.get("volume_24h")
        if price is None:
            flags.append("no price on CMC (no market is reporting trades)")
        if price is not None and not mcap:
            flags.append("zero market cap (no verified supply)")
        if price is not None and not vol:
            flags.append("zero 24h volume (nobody traded it in the last 24 hours)")
        if "derivative" in (t.get("name", "") + t.get("issuer_name", "")).lower():
            flags.append("listed by CMC under Derivatives: typically price exposure only, not a share held in custody")
        if sym_count.get(t.get("symbol"), 0) > 1:
            flags.append(f"ticker '{t.get('symbol')}' is shared with another wrapper of this same stock")
        others = [c for c in crypto_by_sym.get((t.get("symbol") or "").lower(), [])
                  if c["id"] != t.get("crypto_id")]
        if others:
            flags.append(f"ticker '{t.get('symbol')}' is also used by {len(others)} other active "
                         f"token(s) on CMC, e.g. {others[0]['name']}")
        gap = round(100 * (price - mid) / mid, 2) if (price and mid and t in priced) else None
        rows.append({
            "token": t.get("name"), "ticker": t.get("symbol"), "cmc_id": t.get("crypto_id"),
            "issuer": t.get("issuer_name"), "price_usd": price, "market_cap_usd": mcap or 0,
            "volume_24h_usd": vol or 0, "gap_vs_median_pct": gap,
            "status": "LIVE" if t in priced else "NOT TRADING",
            "flags": flags,
        })
    rows.sort(key=lambda r: (r["status"] != "LIVE", -(r["volume_24h_usd"] or 0)))

    live = [r for r in rows if r["status"] == "LIVE"]
    summary = {}
    if live:
        cheap = min(live, key=lambda r: r["price_usd"])
        dear = max(live, key=lambda r: r["price_usd"])
        deepest = max(live, key=lambda r: r["volume_24h_usd"])
        summary = {
            "live_wrappers": len(live), "not_trading": len(rows) - len(live),
            "median_price_usd": round(mid, 4) if mid else None,
            "cheapest": f"{cheap['token']} at ${cheap['price_usd']:,.2f}",
            "most_expensive": f"{dear['token']} at ${dear['price_usd']:,.2f}",
            "spread_pct": round(100 * (dear["price_usd"] - cheap["price_usd"]) / cheap["price_usd"], 2),
            "most_traded": f"{deepest['token']} (${deepest['volume_24h_usd']:,.0f} in 24h)",
            "volume_share_of_most_traded_pct": round(
                100 * deepest["volume_24h_usd"] / max(sum(r["volume_24h_usd"] for r in live), 1), 1),
        }

    return {
        "asset": a.get("name"), "asset_ticker": a.get("symbol"), "asset_type": a.get("asset_type"),
        "rwa_id": a.get("rwa_id"),
        "wrappers_total": len(rows), "summary": summary, "wrappers": rows,
        "real_asset_trades_on": [m.get("exchange", {}).get("name") for m in a.get("tradfi_markets") or []],
        "cmc_average_tokenized_price": a.get("average_tokenized_price"),
        "data_age_min": _minutes_old(a.get("last_updated")),
        "important": ("CMC does not provide the real stock's price, so wrappers are compared with each "
                      "other only. Wrappers can be different legal products (derivatives, debt "
                      "securities, custodial shares); same ticker does not mean same thing."),
    }


def compare_wrappers(asset, client, tokens_map=None):
    assets, matched_by, err = fetch_assets(asset, client)
    if not assets:
        return {"query": asset, "decision": "UNKNOWN",
                "message": (f"CMC's real-world-asset data has nothing matching '{asset}'. "
                            "Try the stock ticker (e.g. NVDA) or name (e.g. nvidia).")
                + (f" API said: {err.message}" if err else "")}
    results = [analyse_asset(a, tokens_map) for a in assets]
    return {"query": asset, "matched_by": matched_by, "decision": "ANSWER" if len(results) == 1 else "ASK",
            "assets": results,
            "evidence": {"source": "CoinMarketCap Pro API", "endpoint": ENDPOINT,
                         "credits_used": client.credits_used,
                         "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")}}
