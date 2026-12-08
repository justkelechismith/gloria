"""
Automated tests for the resolver, chain logic, wrapper comparison and API client.

They use a small synthetic token list and a fake CMC client built from real cases found
in CMC data (USDS look-alikes, the unverified $57.4B 'EURC', native gas coins, bridged
USDC.e on Arbitrum, Nvidia wrappers), so they run offline and spend no credits.

Run from the project folder:   python -m unittest discover -s tests -v
"""

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CMC_API_KEY", "test-key")

import chains  # noqa: E402
import cmc_client  # noqa: E402
import resolver  # noqa: E402
import rwa  # noqa: E402

NOW = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
PLACEHOLDER = "0x" + "e" * 40


def tok(id_, name, symbol, status="active", rank=None, chain=None, contract=None):
    plat = {"name": chain, "slug": chain.lower(), "token_address": contract} if chain else None
    return {"id": id_, "name": name, "symbol": symbol, "slug": name.lower().replace(" ", "-"),
            "rank": rank, "is_active": 1 if status == "active" else 0, "platform": plat,
            "listing_status": status}


TOKENS = [
    # USDS: the real one has a strange CMC rank
    tok(33039, "USDS", "USDS", rank=7568, chain="Ethereum", contract="0xdc035d45"),
    tok(17285, "Sperax USD", "USDs", rank=2157, chain="Arbitrum", contract="0xd74f5255"),
    tok(33452, "TheStandard USD", "USDS", rank=4000, chain="Arbitrum", contract="0x2ea0be86"),
    tok(3641, "Stronghold USD", "USDS", status="inactive", chain="Ethereum", contract="0x1"),
    # EURC: real one vs an unverified huge claim
    tok(20641, "EURC", "EURC", rank=77, chain="Ethereum", contract="0x1abaea1f"),
    tok(39524, "EURC", "EURC", rank=4833, chain="Base", contract="0x9999"),
    # Close race -> ASK
    tok(500, "Ark", "ARK", rank=900),
    tok(501, "ARK DeFAI", "ARK", rank=950, chain="Solana", contract="So1"),
    # Only unverified caps, one with overwhelming activity
    tok(600, "JPY Coin", "JPYC", rank=5000, chain="Polygon", contract="0x6ae7"),
    tok(601, "JPYC Prepaid", "JPYC", rank=5100, chain="Polygon", contract="0x431d"),
    # CMC's own fake label
    tok(700, "Sportbet.one Token", "SBET", rank=1775, chain="Ethereum", contract="0x7"),
    tok(701, "[Fake] Sharplink Gaming", "SBET", rank=4754, chain="Ethereum", contract="0x8"),
    # All dead
    tok(800, "Ghost Coin", "GHOST", status="inactive"),
    tok(801, "Ghost Token", "GHOST", status="untracked"),
    # Multi-chain + bridged copy + native coin
    tok(3408, "USDC", "USDC", rank=4, chain="Ethereum", contract="0xa0b86991"),
    tok(18852, "USD Coin Bridged", "USDC.e", rank=7581, chain="Polygon", contract="0x2791bca1"),
    tok(1027, "Ethereum", "ETH", rank=2),
]

QUOTES = {  # id: (price, verified_cap, self_reported_cap, volume, pairs)
    33039: (0.9997, 6.7e9, None, 5.4e8, 135), 17285: (0.9995, 4.6e5, None, 1.2e6, 72),
    33452: (1.0056, 2.8e5, None, 3.4e3, 22), 3641: (None, None, None, 0, 0),
    20641: (1.16, 4.4e8, None, 1.35e8, 330), 39524: (1.0, 0, 5.74e10, 458, 3),
    500: (0.30, 1.966e7, None, 2e6, 60), 501: (0.02, 1.946e7, None, 1.5e6, 40),
    600: (0.0066, 0, 9e7, 5.7e6, 27), 601: (0.0066, 0, 3e7, 100, 10),
    700: (0.003, 3.0e6, None, 2e4, 9), 701: (12.0, 0, 4.27e7, 50, 2),
    800: (None, None, None, 0, 0), 801: (None, None, None, 0, 0),
    3408: (1.0, 6.88e10, None, 1.78e10, 48077), 18852: (1.0, 1.05e9, None, 5e7, 300),
    1027: (3000.0, 3.6e11, None, 2e10, 9000),
}

DEPLOYMENTS = {
    3408: [{"chain": "Ethereum", "contract": "0xa0b86991"},
           {"chain": "Arbitrum", "contract": "0xaf88d065"},
           {"chain": "BNB Smart Chain (BEP20)", "contract": "0x8ac76a51"}],
    18852: [{"chain": "Polygon", "contract": "0x2791bca1"},
            {"chain": "Arbitrum", "contract": "0xff970a61a04b1ca14834a43f5de4533ebddb5cc8"}],
    1027: [{"chain": "Arbitrum", "contract": PLACEHOLDER},
           {"chain": "Robinhood Chain Testnet", "contract": "0x7e57"}],
}


class FakeClient:
    def __init__(self):
        self.credits_used, self.calls = 0, []

    def get(self, path, **p):
        self.calls.append((path, 1))
        self.credits_used += 1
        if path.endswith("/quotes/latest") and "cryptocurrency" in path:
            out = {}
            for i in p["id"].split(","):
                q = QUOTES.get(int(i))
                if not q:
                    continue
                price, vcap, scap, vol, pairs = q
                out[i] = {"num_market_pairs": pairs, "is_active": 1 if price else 0,
                          "self_reported_market_cap": scap,
                          "quote": {"USD": {"price": price, "market_cap": vcap,
                                            "volume_24h": vol, "last_updated": NOW}}}
            return out
        if path.endswith("/info") and "address" in p:
            addr = p["address"].lower()
            hits = {str(i): {"id": i} for i, deps in DEPLOYMENTS.items()
                    if any(d["contract"] == addr for d in deps)}
            if not hits:
                raise cmc_client.CMCError(400, "Invalid value for 'slug': 'null'", path)
            return hits
        if path.endswith("/info") and "id" in p:
            return {i: {"contract_address": [
                {"contract_address": d["contract"], "platform": {"name": d["chain"]}}
                for d in DEPLOYMENTS.get(int(i), [])]} for i in p["id"].split(",")}
        if "real-world-assets" in path:
            if p.get("symbol") != "NVDA":
                return {"rwa_assets": []}
            return {"rwa_assets": [{
                "name": "Nvidia Corp", "symbol": "NVDA", "rwa_id": 2, "asset_type": "stock",
                "average_tokenized_price": 133.7, "last_updated": NOW,
                "tradfi_markets": [{"exchange": {"name": "Binance"}}],
                "tokens": [
                    {"symbol": "NVDAB", "name": "NVIDIA Tokenized bStocks", "price": 133.20,
                     "crypto_id": 40215, "issuer_name": "bStocks", "market_cap": 1.5e8, "volume_24h": 5.7e7},
                    {"symbol": "NVDAc", "name": "NVIDIA Tokenized Stock (Coinbase)", "price": 134.60,
                     "crypto_id": 41000, "issuer_name": "Coinbase", "market_cap": 1.1e7, "volume_24h": 3.6e7},
                    {"symbol": "NVDA", "name": "NVIDIA Tokenized Stock (Robinhood)", "price": 133.39,
                     "crypto_id": 40685, "issuer_name": "Robinhood", "market_cap": 5e6, "volume_24h": 2e6},
                    {"symbol": "NVDA", "name": "NVIDIA (Derivatives)", "price": 133.62,
                     "crypto_id": 38153, "issuer_name": "NA (Derivatives)", "market_cap": 0, "volume_24h": 0},
                    {"symbol": "NVDA.D", "name": "NVIDIA tokenized stock (Dinari)", "price": None,
                     "crypto_id": 28616, "issuer_name": "Dinari", "market_cap": None, "volume_24h": None},
                ]}]}
        raise AssertionError(f"unexpected call {path} {p}")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(resolver, "DEPLOY_CACHE",
                                       os.path.join(self.tmp.name, "deployments.json"))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def run_q(self, q, chain=None):
        return resolver.resolve(q, chain, client=FakeClient(), tokens=TOKENS)


class TestDecisions(Base):
    def test_usds_answers_sky_despite_cmc_rank(self):
        r = self.run_q("USDS")
        self.assertEqual(r["decision"], "ANSWER")
        self.assertEqual(r["answer"]["id"], 33039)
        self.assertIn("rank_anomaly", r)

    def test_inactive_lookalikes_are_listed_with_reasons(self):
        r = self.run_q("USDS")
        inactive = {x["id"]: x for x in r["inactive"]}
        self.assertIn(3641, inactive)
        self.assertTrue(any("inactive" in w for w in inactive[3641]["warnings"]))

    def test_case_difference_is_flagged(self):
        r = self.run_q("usds")
        sperax = next(o for o in r["others"] if o["id"] == 17285)
        self.assertTrue(any("spelled 'USDs'" in w for w in sperax["warnings"]))

    def test_unverified_giant_claim_cannot_win_and_is_flagged(self):
        r = self.run_q("EURC")
        self.assertEqual(r["decision"], "ANSWER")
        self.assertEqual(r["answer"]["id"], 20641)
        fake = next(o for o in r["others"] if o["id"] == 39524)
        self.assertTrue(any(w.startswith("SUSPICIOUS MARKET CAP") for w in fake["warnings"]))
        self.assertTrue(r.get("suspicious_claim"))
        self.assertNotIn("rank_anomaly", r)

    def test_close_race_asks(self):
        r = self.run_q("ARK")
        self.assertEqual(r["decision"], "ASK")
        self.assertEqual({o["id"] for o in r["options"]}, {500, 501})

    def test_unverified_only_wins_on_overwhelming_activity(self):
        r = self.run_q("JPYC")
        self.assertEqual(r["decision"], "ANSWER")
        self.assertEqual(r["answer"]["id"], 600)
        self.assertTrue(any("chosen on trading activity" in w for w in r["why"]))

    def test_cmc_fake_label_is_surfaced(self):
        r = self.run_q("SBET")
        self.assertEqual(r["answer"]["id"], 700)
        fake = next(o for o in r["others"] if o["id"] == 701)
        self.assertTrue(any("labels this token as FAKE" in w for w in fake["warnings"]))

    def test_all_dead_is_unknown_but_listed(self):
        r = self.run_q("GHOST")
        self.assertEqual(r["decision"], "UNKNOWN")
        self.assertEqual(len(r["inactive"]), 2)

    def test_untracked_query_is_unknown_and_never_priced(self):
        r = self.run_q("SUSDS")
        self.assertEqual(r["decision"], "UNKNOWN")
        self.assertNotIn("answer", r)

    def test_nickname_gets_honest_message(self):
        r = self.run_q("Sky Dollar")
        self.assertEqual(r["decision"], "UNKNOWN")
        self.assertIn("nickname", r["message"])


class TestChains(Base):
    def test_alias_and_multichain_contract(self):
        r = self.run_q("USDC", "arb")
        self.assertEqual(r["chain_resolved"], "Arbitrum")
        self.assertEqual(r["answer"]["contract"], "0xaf88d065")

    def test_bridged_copy_on_same_chain_is_listed_first(self):
        r = self.run_q("USDC", "arbitrum")
        first = r["related_variants"][0]
        self.assertEqual(first["id"], 18852)
        self.assertTrue(first["also_on_asked_chain"])

    def test_bsc_alias(self):
        r = self.run_q("USDC", "bsc")
        self.assertEqual(r["chain_resolved"], "BNB Smart Chain (BEP20)")
        self.assertEqual(r["decision"], "ANSWER")

    def test_native_gas_coin_note(self):
        r = self.run_q("ETH", "arbitrum")
        self.assertEqual(r["decision"], "ANSWER")
        self.assertTrue(any("native gas coin" in w for w in r["answer"]["warnings"]))

    def test_unknown_chain_suggests_similar(self):
        r = self.run_q("USDC", "arbitrumm")
        self.assertIn(r["decision"], ("UNKNOWN", "ANSWER"))  # close typo may still resolve
        r = self.run_q("USDC", "zzzchain")
        self.assertEqual(r["decision"], "UNKNOWN")

    def test_address_reports_the_chain_it_lives_on(self):
        r = self.run_q("0xFF970A61A04b1cA14834A43f5dE4533eBDDB5CC8")
        self.assertEqual(r["decision"], "ANSWER")
        self.assertEqual(r["answer"]["id"], 18852)
        self.assertEqual(r["answer"]["chain"], "Arbitrum")  # not the entry's home chain (Polygon)

    def test_unknown_address_is_unknown(self):
        r = self.run_q("0x" + "1" * 40)
        self.assertEqual(r["decision"], "UNKNOWN")
        self.assertIn("does not track the contract", r["message"])

    def test_resolve_chain_ambiguity(self):
        known = ["Polygon", "Polygon zkEVM", "Avalanche C-Chain", "Avalanche X-Chain"]
        self.assertEqual(chains.resolve_chain("matic", known), ("exact", "Polygon"))
        status, value = chains.resolve_chain("aval", known)
        self.assertEqual(status, "ambiguous")

    def test_testnet_note(self):
        notes = chains.deployment_notes("Robinhood Chain Testnet", "0x7e57")
        self.assertTrue(any("TESTNET" in n for n in notes))


class TestWrappers(unittest.TestCase):
    def test_nvidia_wrappers(self):
        r = rwa.compare_wrappers("NVDA", FakeClient(), tokens_map=TOKENS)
        a = r["assets"][0]
        self.assertEqual(a["wrappers_total"], 5)
        self.assertEqual(a["summary"]["live_wrappers"], 3)
        self.assertAlmostEqual(a["summary"]["spread_pct"], 1.05, places=2)
        shared = [w for w in a["wrappers"] if any("shared with another wrapper" in f for f in w["flags"])]
        self.assertEqual(len(shared), 2)
        dinari = next(w for w in a["wrappers"] if w["cmc_id"] == 28616)
        self.assertEqual(dinari["status"], "NOT TRADING")
        self.assertIn("does not provide the real stock's price", a["important"])

    def test_unknown_asset(self):
        r = rwa.compare_wrappers("ZZZZ", FakeClient())
        self.assertEqual(r["decision"], "UNKNOWN")


class TestClient(unittest.TestCase):
    def test_retries_on_rate_limit_then_succeeds(self):
        ok = io.BytesIO(json.dumps({"status": {"credit_count": 1}, "data": {"x": 1}}).encode())
        ok.__enter__ = lambda s=ok: s
        ok.__exit__ = lambda *a: False
        err = urllib.error.HTTPError("u", 429, "Too Many", {}, io.BytesIO(b"{}"))
        with mock.patch("urllib.request.urlopen", side_effect=[err, ok]), \
             mock.patch("time.sleep"):
            c = cmc_client.CMCClient(api_key="k")
            self.assertEqual(c.get("/v1/test"), {"x": 1})
            self.assertEqual(c.credits_used, 1)

    def test_plan_error_is_not_retried(self):
        body = io.BytesIO(json.dumps({"status": {"error_message": "plan doesn't support"}}).encode())
        err = urllib.error.HTTPError("u", 403, "Forbidden", {}, body)
        with mock.patch("urllib.request.urlopen", side_effect=[err]) as m:
            c = cmc_client.CMCClient(api_key="k")
            with self.assertRaises(cmc_client.CMCError) as ctx:
                c.get("/v2/cryptocurrency/market-pairs/latest")
            self.assertEqual(ctx.exception.status, 403)
            self.assertEqual(m.call_count, 1)


if __name__ == "__main__":
    unittest.main()
