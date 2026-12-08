"""
Gloria - MCP server that makes sure an AI agent knows WHICH crypto asset it's talking
about before it answers, using CoinMarketCap data.

Tools:
  resolve_asset          - which token does a ticker / name / contract mean? (ANSWER / ASK / UNKNOWN)
  compare_wrappers       - every token that wraps one tokenized stock, side by side
  ticker_lookalikes      - how many tokens share a ticker, and global collision stats (0 credits)

Run by Claude Desktop or any MCP client (see README for the config). The CMC key comes from the
CMC_API_KEY environment variable set in that config, never from code.
"""

import json
import os
import sys

# Works with the MCP Python SDK v2 (MCPServer) and v1 (FastMCP).
try:
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # pragma: no cover - SDK v1
    from mcp.server.fastmcp import FastMCP as _Server

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import resolver  # noqa: E402
import rwa  # noqa: E402
from cmc_client import CMCClient, CMCError  # noqa: E402
from http_app import CreditBudget  # noqa: E402

BUDGET = CreditBudget()   # unlimited for local use; HTTP mode sets a daily limit
MAX_INPUT = 256           # no ticker, name or address is longer than this
NO_FIGURES = "Gloria could not check this. Do not state any price or market figures for it."

INSTRUCTIONS = """\
You have Gloria's tools, which check WHICH crypto asset a user means, using CoinMarketCap data.
Nearly 1 in 4 active tokens on CoinMarketCap shares its ticker with another token, so:

1. Before stating any price, market cap or fact about a crypto token, call resolve_asset
   with the ticker, name or contract address (and the chain, if the user named one).
   The tool matches exact tickers and names. If the user uses a nickname or description
   ("Sky Dollar", "the Solana memecoin with the dog"), pass the ticker you believe they mean,
   and if the result is UNKNOWN for a nickname, retry once with the ticker before concluding.
2. If the decision is ASK: do NOT pick one. Ask the user the question, listing the options
   with their chain and market cap.
3. If the decision is UNKNOWN: say CoinMarketCap does not track it. Never invent a price.
   'Similar names' are different assets; mention them only as things to double-check.
   If the result has exists_on_other_chains, the token is real but not on the chain asked:
   say which chains CMC does list, and warn that a same-named token on the asked chain is unverified.
4. If the decision is ANSWER: give the answer AND briefly say why it's the right token,
   mention look-alikes and any warnings (inactive, self-reported market cap, bridged copy,
   native gas coin, testnet), and state the data age from the evidence.
5. Never hide inactive look-alikes; mention that they exist when relevant.
6. For tokenized stocks (e.g. "tokenized Nvidia", "NVDA token"), call compare_wrappers and
   point out wrappers that share a ticker, aren't trading, or are derivatives rather than
   held shares. Never compare prices of wrappers flagged as a different unit or stale price.
   compare_wrappers searches by ticker: pass TSLA rather than 'tesla' when you know it.
7. If any tool returns ERROR, say Gloria couldn't check it and state no figures for that asset.
8. Always end with the source: CoinMarketCap, with the time checked.
"""

server = _Server(name="gloria", instructions=INSTRUCTIONS)


def _client():
    return CMCClient()


def _tokens(client):
    return resolver.load_map(client)


def _safe(fn, *inputs):
    """Never let a tool call crash: an agent that gets a raw exception may improvise an answer."""
    if any(len(x or "") > MAX_INPUT for x in inputs):
        return {"decision": "UNKNOWN", "input_error": True,
                "message": f"Input longer than {MAX_INPUT} characters; no ticker, name or address is that long."}
    if BUDGET.exhausted():
        return {"decision": "ERROR", "message": "Gloria's daily CoinMarketCap credit budget is used up; "
                "it resets at 00:00 UTC.", "agent_note": NO_FIGURES}
    try:
        result = fn()
    except (CMCError, RuntimeError) as e:
        return {"decision": "ERROR", "message": str(e), "agent_note": NO_FIGURES}
    except Exception as e:  # unexpected data shape from the API, or a bug in Gloria
        return {"decision": "ERROR", "message": f"internal error ({type(e).__name__}: {e})",
                "agent_note": NO_FIGURES}
    if isinstance(result, dict):
        BUDGET.add((result.get("evidence") or {}).get("credits_used", 0))
    return result


@server.tool()
def resolve_asset(query: str, chain: str | None = None) -> dict:
    """Work out which crypto asset a ticker, name or contract address refers to.

    Args:
        query: a ticker (e.g. "USDS"), a name (e.g. "Sky Dollar") or a contract address.
        chain: optional chain the user mentioned (e.g. "arbitrum", "bsc", "solana").

    Returns a decision: ANSWER (with the token, live price and reasons), ASK (several
    plausible tokens; ask the user which one), or UNKNOWN (not tracked by CoinMarketCap).
    Inactive look-alikes and related bridged/wrapped copies are always listed.
    """
    def run():
        client = _client()
        return resolver.resolve(query, chain, client=client, tokens=_tokens(client))
    return _safe(run, query, chain)


@server.tool()
def compare_wrappers(asset: str) -> dict:
    """Compare every token that wraps one tokenized stock or real-world asset.

    Args:
        asset: the asset's ticker (e.g. "NVDA", "TSLA", "SPY", "GOLD"). Names like "tesla"
            are tried too, but CMC's endpoint searches by ticker, so a ticker is more reliable.

    Returns each wrapper's issuer, price, market cap, volume, its price gap versus the
    median wrapper, and flags: shared tickers, not trading, derivatives products, wrappers
    quoted in a different unit (e.g. per gram vs per troy ounce) and stale prices.
    """
    def run():
        client = _client()
        return rwa.compare_wrappers(asset, client, tokens_map=_tokens(client))
    return _safe(run, asset)


@server.tool()
def ticker_lookalikes(ticker: str | None = None) -> dict:
    """How many CoinMarketCap tokens share a ticker. Uses the cached token list (0 credits).

    Args:
        ticker: optional ticker to inspect. If omitted, returns overall collision statistics.
    """
    def run():
        tokens = _tokens(_client())
        active = [t for t in tokens if t.get("listing_status") == "active"]
        if ticker:
            matches = [t for t in tokens if (t.get("symbol") or "").lower() == ticker.lower()]
            by_status = {}
            for t in matches:
                by_status.setdefault(t.get("listing_status", "active"), []).append(
                    {"name": t["name"], "symbol": t["symbol"], "id": t["id"],
                     "chain": (t.get("platform") or {}).get("name") or "own blockchain"})
            return {"ticker": ticker, "tokens_using_it": len(matches),
                    "by_listing_status": by_status}
        counts = {}
        for t in active:
            k = (t.get("symbol") or "").lower()
            counts[k] = counts.get(k, 0) + 1
        shared = {k: v for k, v in counts.items() if v > 1}
        in_shared = sum(shared.values())
        worst = sorted(shared.items(), key=lambda kv: kv[1], reverse=True)[:10]
        return {"active_tokens": len(active), "total_listed": len(tokens),
                "tickers_shared_by_2plus": len(shared), "tokens_sharing_a_ticker": in_shared,
                "pct_sharing": round(100 * in_shared / max(len(active), 1), 1),
                "most_shared": [{"ticker": k.upper(), "active_tokens": v} for k, v in worst]}
    return _safe(run, ticker)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Gloria MCP server. Default: stdio (Claude Desktop).")
    ap.add_argument("--http", action="store_true", help="serve over HTTP instead of stdio")
    ap.add_argument("--host", default=os.environ.get("GLORIA_HOST", "127.0.0.1"),
                    help="use 0.0.0.0 on a hosting service")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--public", action="store_true",
                    help="allow HTTP with no access token (anyone with the URL spends your credits)")
    args = ap.parse_args(argv)
    if not args.http:
        server.run()
        return
    import http_app
    http_app.serve(server, BUDGET, args.host, args.port, allow_public=args.public)


if __name__ == "__main__":
    main()
