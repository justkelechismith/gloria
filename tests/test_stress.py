"""
Regression tests for the issues found in the live stress test (docs/STRESS_TEST.md).

Each test reproduces one real case seen in CMC data on 2026-12-08, offline and at 0 credits.
Run from the project folder:   python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import test_resolver as base  # noqa: E402  (reuses the synthetic tokens and fake client)
import rwa  # noqa: E402
import mcp_server  # noqa: E402

NOW = base.NOW


def w(name, symbol, price, vol, mcap=1e6, issuer="Issuer", cid=1):
    return {"name": name, "symbol": symbol, "price": price, "volume_24h": vol,
            "market_cap": mcap, "issuer_name": issuer, "crypto_id": cid}


GOLD = {"name": "Gold", "symbol": "GOLD", "rwa_id": 1, "asset_type": "commodity",
        "last_updated": NOW, "tradfi_markets": [], "tokens": [
            w("Tether Gold", "XAUt", 3764.38, 2.3e8, cid=5176),
            w("PAX Gold", "PAXG", 3764.51, 1.4e8, cid=4705),
            w("Comtech Gold", "CGO", 121.59, 7.7e5, cid=20245),      # per gram
            w("Matrixdock Gold", "XAUM", 3780.37, 4.6e5, cid=34212),
            w("Tether Gold Tokens", "XAUT0", 3750.04, 3.2e5, cid=37082),
            w("VNX Gold", "VNXAU", 119.50, 0, cid=22492),             # per gram, not trading
        ]}

TESLA = {"name": "Tesla, Inc.", "symbol": "TSLA", "rwa_id": 14, "asset_type": "stock",
         "last_updated": NOW,
         "tradfi_markets": [{"exchange": None}, {"exchange": {"name": "Binance"}}, "junk"],
         "tokens": [
             w("Tesla tokenized stock (xStock)", "TSLAX", 368.79, 3.8e7, cid=37004),
             w("Tesla Tokenized bStocks", "TSLAB", 369.18, 2.2e7, cid=40214),
             w("Tesla Tokenized Stock (Ondo)", "TSLAon", 368.78, 1.5e7, cid=38029),
             w("Tesla Tokenized Stock (Hyperliquid)", "TSLA", 1448.76, 0, cid=39618),  # stale
             {"name": None, "symbol": None, "price": 368.9, "volume_24h": 1e5,      # nulls
              "market_cap": None, "issuer_name": None, "crypto_id": 1},
         ]}

SILVER = {"name": "Silver", "symbol": "SILVER", "rwa_id": 5, "asset_type": "commodity",  # live, 2026-12-08
          "last_updated": NOW, "tradfi_markets": [], "tokens": [
              w("Kinesis Silver", "KAG", 44.1409, 76917, mcap=0, cid=24439),
              w("Silver Token", "XAGX", 45.6389, 0, mcap=0, cid=32149),
              w("Silver (Grams)", "GRAMS", 1.4698, 0, mcap=0, cid=37080),
              {"name": None, "symbol": None, "price": None, "volume_24h": None,      # the crash case
               "market_cap": None, "issuer_name": "NA (Derivatives)", "crypto_id": 39318},
              w("Silver (Derivatives)", "XAG", 45.8096, 0, mcap=0, issuer="NA (Derivatives)", cid=39343),
          ]}

DERIV_MAP = [
    {"id": 38152, "name": "Tesla (Derivatives)", "symbol": "TSLA", "listing_status": "active"},
    {"id": 40683, "name": "Caterpillar, Inc. Common Stock (Derivatives)", "symbol": "CAT",
     "listing_status": "inactive"},
]


class RWAClient:
    """CMC's RWA endpoint as observed: tickers work, a slug answers 'Missing required parameter'."""
    def __init__(self, assets):
        self.assets, self.credits_used, self.calls = assets, 0, []

    def get(self, path, **p):
        self.calls.append((path, p))
        self.credits_used += 1
        if "slug" in p:
            raise base.cmc_client.CMCError(400, "Missing required parameter", path)
        return {"rwa_assets": [a for a in self.assets if a["symbol"] == p.get("symbol")]}


class TestWrappers(unittest.TestCase):
    def test_gram_priced_gold_is_not_a_3000pct_spread(self):
        r = rwa.analyse_asset(GOLD)
        s = r["summary"]
        self.assertLess(s["spread_pct"], 1.0)
        self.assertIn("Comtech Gold", s["excluded_from_price_comparison"])
        cgo = next(x for x in r["wrappers"] if x["ticker"] == "CGO")
        vnx = next(x for x in r["wrappers"] if x["ticker"] == "VNXAU")
        self.assertTrue(any("per gram" in f for f in cgo["flags"]))
        self.assertTrue(any("per gram" in f for f in vnx["flags"]))
        self.assertIsNone(cgo["gap_vs_median_pct"])
        self.assertIn("commodity", r["important"])

    def test_stale_price_flagged_and_nulls_do_not_crash(self):
        r = rwa.analyse_asset(TESLA, DERIV_MAP)
        hl = next(x for x in r["wrappers"] if x["cmc_id"] == 39618)
        self.assertTrue(any(f.startswith("stale price") for f in hl["flags"]))
        self.assertEqual(r["real_asset_trades_on"], [None, "Binance"])

    def test_live_silver_null_wrapper_grams_and_single_live(self):
        r = rwa.analyse_asset(SILVER)
        grams = next(x for x in r["wrappers"] if x["ticker"] == "GRAMS")
        self.assertTrue(any("its name says grams" in f for f in grams["flags"]))
        self.assertFalse(any(f.startswith("stale price") for f in grams["flags"]))
        s = r["summary"]
        self.assertNotIn("spread_pct", s)
        self.assertIn("only one wrapper", s["price_comparison"])
        nameless = next(x for x in r["wrappers"] if x["cmc_id"] == 39318)
        self.assertIsNone(nameless["token"])

    def test_name_maps_to_ticker_via_derivatives_listing(self):
        self.assertEqual(rwa.name_to_tickers("tesla", DERIV_MAP), ["TSLA"])
        self.assertEqual(rwa.name_to_tickers("Caterpillar", DERIV_MAP), ["CAT"])
        r = rwa.compare_wrappers("tesla", RWAClient([TESLA]), DERIV_MAP)
        self.assertEqual(r["decision"], "ANSWER")
        self.assertEqual(r["matched_by"], "name -> ticker TSLA")

    def test_unknown_asset_message_has_no_raw_api_error(self):
        r = rwa.compare_wrappers("treasury", RWAClient([]), DERIV_MAP)
        self.assertEqual(r["decision"], "UNKNOWN")
        self.assertNotIn("Missing required parameter", r["message"])

    def test_empty_asset(self):
        r = rwa.compare_wrappers("   ", RWAClient([]))
        self.assertTrue(r["input_error"])


class TestServerNeverCrashes(unittest.TestCase):
    def test_unexpected_exception_becomes_error_decision(self):
        def boom():
            raise TypeError("can only concatenate str (not \"NoneType\") to str")
        r = mcp_server._safe(boom)
        self.assertEqual(r["decision"], "ERROR")
        self.assertIn("Do not state any price", r["agent_note"])


class TestResolverEdges(base.Base):
    def test_empty_query_makes_no_api_call(self):
        client = base.FakeClient()
        r = base.resolver.resolve("   ", client=client, tokens=base.TOKENS)
        self.assertTrue(r["input_error"])
        self.assertEqual(client.calls, [])

    def test_cashtag_resolves_to_the_plain_ticker(self):
        r = self.run_q("  $usdc ")
        self.assertEqual(r["decision"], "ANSWER")
        self.assertEqual(r["answer"]["id"], 3408)
        self.assertIn("cashtag", r["answer"]["matched_on"])

    def test_known_token_on_wrong_chain_says_where_it_is(self):
        r = self.run_q("USDC", chain="solana")
        self.assertEqual(r["decision"], "UNKNOWN")
        e = r["exists_on_other_chains"][0]
        self.assertEqual(e["id"], 3408)
        self.assertIn("Arbitrum", e["chains"])
        self.assertIn("exists on CoinMarketCap", r["message"])
        self.assertEqual(r["did_you_mean"], [])

    def test_shared_address_does_not_pick_a_chain_silently(self):
        shared = "0xe3f5a90f9cb311505cd691a46596599aa1a0ad7d"
        deps = dict(base.DEPLOYMENTS)
        deps[3408] = deps[3408] + [{"chain": "Wemix", "contract": shared},
                                   {"chain": "Moonriver", "contract": shared}]
        with mock.patch.object(base, "DEPLOYMENTS", deps):
            r = self.run_q(shared)
        self.assertEqual(r["answer"]["id"], 3408)
        self.assertIn("Wemix or Moonriver", r["answer"]["chain"])
        self.assertTrue(any("confirm which chain" in x for x in r["answer"]["warnings"]))

    def test_dozens_of_dead_lookalikes_are_capped_and_counted(self):
        dead = [base.tok(90000 + i, f"Dead Cat {i}", "DCAT", status="untracked") for i in range(30)]
        live = base.tok(89999, "Live Cat", "DCAT", rank=500)
        quotes = dict(base.QUOTES)
        quotes[89999] = (1.0, 5e6, None, 1e5, 20)
        with mock.patch.object(base, "QUOTES", quotes):
            r = base.resolver.resolve("DCAT", client=base.FakeClient(), tokens=base.TOKENS + dead + [live])
        self.assertEqual(r["answer"]["id"], 89999)
        self.assertEqual(len(r["inactive"]), base.resolver.INACTIVE_SHOW)
        self.assertEqual(r["inactive_total"], 30)
        self.assertEqual(r["inactive_omitted"], 30 - base.resolver.INACTIVE_SHOW)
        self.assertTrue(r["inactive_reason_counts"])

    def test_cap_never_hides_a_suspicious_claim(self):
        # Found by the replay: a dead token with a huge unverified claim, zero volume and few
        # venues sorted last and could be cut by the cap.
        dead = [base.tok(90000 + i, f"Dead Cat {i}", "DCAT", status="untracked") for i in range(30)]
        claimer = base.tok(91000, "Mega Cat", "DCAT", rank=9000)
        live = base.tok(89999, "Live Cat", "DCAT", rank=500)
        quotes = dict(base.QUOTES)
        quotes[89999] = (1.0, 5e6, None, 1e5, 20)
        quotes[91000] = (0.5, 0, 9e9, 0, 0)          # $9B claim, no volume
        for d in dead:
            quotes[d["id"]] = (None, None, None, 0, 5)  # more venues than the claimer
        with mock.patch.object(base, "QUOTES", quotes):
            r = base.resolver.resolve("DCAT", client=base.FakeClient(),
                                      tokens=base.TOKENS + dead + [claimer, live])
        self.assertTrue(r.get("suspicious_claim"))
        shown = {o["id"]: o for o in r["inactive"]}
        self.assertIn(91000, shown)
        self.assertTrue(any(w.startswith("SUSPICIOUS") for w in shown[91000]["warnings"]))
        self.assertEqual(r["inactive_total"], 31)

    def test_ask_reason_says_what_was_missing(self):
        # Live $toad case: Toad has the only verified cap but trails on volume and venues.
        toad = base.tok(31598, "Toad", "$TOAD", rank=2507, chain="Solana", contract="FViM")
        pepe = base.tok(41866, "The Toad Pepe", "TOAD", rank=4367, chain="Solana", contract="A13o")
        quotes = dict(base.QUOTES)
        quotes[31598] = (0.0002, 217490, 224758, 444, 15)
        quotes[41866] = (0.0003, 0, 305353, 26021, 23)
        with mock.patch.object(base, "QUOTES", quotes):
            r = base.resolver.resolve("$toad", client=base.FakeClient(), tokens=base.TOKENS + [toad, pepe])
        self.assertEqual(r["decision"], "ASK")
        self.assertTrue(any(w.startswith("but it trails The Toad Pepe") for w in r["why_asking"]))

    def test_very_long_query_is_not_echoed_in_full(self):
        q = "'; DROP TABLE tokens; -- " + "a" * 200
        r = self.run_q(q)
        self.assertEqual(r["decision"], "UNKNOWN")
        self.assertLess(len(r["message"]), 300)


if __name__ == "__main__":
    unittest.main()
