"""
HTTP mode: real MCP requests through the guard (token, rate limit, credit budget, size cap).
CMC is faked, so these run offline and spend no credits.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from starlette.testclient import TestClient  # noqa: E402
except ImportError:  # older Starlette needs httpx for its test client
    raise unittest.SkipTest("starlette.testclient unavailable (pip install httpx)")

import test_resolver as base  # noqa: E402
import http_app  # noqa: E402
import mcp_server  # noqa: E402

TOKEN = "test-token-123"
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def rpc(method, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


INIT = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                          "clientInfo": {"name": "test", "version": "1"}})


class HTTPBase(unittest.TestCase):
    per_minute = 100
    budget_limit = 1000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(base.resolver, "DEPLOY_CACHE", os.path.join(self.tmp.name, "d.json")),
            mock.patch.object(mcp_server, "_client", lambda: base.FakeClient()),
            mock.patch.object(mcp_server, "_tokens", lambda client: base.TOKENS),
        ]
        for p in self.patches:
            p.start()
        self.budget = http_app.CreditBudget(self.budget_limit)
        self.budget_patch = mock.patch.object(mcp_server, "BUDGET", self.budget)
        self.budget_patch.start()
        app = http_app.build_app(mcp_server.server, self.budget, token=TOKEN,
                                 per_minute=self.per_minute, trust_proxy=False)
        self.client = TestClient(app, base_url="http://127.0.0.1:8000")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.budget_patch.stop()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def post(self, body, auth=True, url="/mcp"):
        h = dict(HEADERS)
        if auth:
            h["Authorization"] = f"Bearer {TOKEN}"
        return self.client.post(url, headers=h, content=json.dumps(body))

    def call_tool(self, name, args):
        r = self.post(rpc("tools/call", {"name": name, "arguments": args}, id_=2))
        self.assertEqual(r.status_code, 200, r.text)
        result = r.json()["result"]
        if result.get("structuredContent"):
            sc = result["structuredContent"]
            return sc.get("result", sc)
        return json.loads(result["content"][0]["text"])


class TestGuard(HTTPBase):
    def test_health_needs_no_token_and_hides_nothing_secret(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["auth_required"])
        self.assertNotIn(TOKEN, r.text)

    def test_no_token_is_rejected(self):
        self.assertEqual(self.post(INIT, auth=False).status_code, 401)

    def test_wrong_token_is_rejected(self):
        h = dict(HEADERS, Authorization="Bearer nope")
        self.assertEqual(self.client.post("/mcp", headers=h, content=json.dumps(INIT)).status_code, 401)

    def test_token_in_url_works(self):
        r = self.post(INIT, auth=False, url=f"/mcp?token={TOKEN}")
        self.assertEqual(r.status_code, 200, r.text)

    def test_oversized_body_rejected(self):
        h = dict(HEADERS, Authorization=f"Bearer {TOKEN}")
        r = self.client.post("/mcp", headers=h, content=b"x" * (http_app.MAX_BODY + 1))
        self.assertEqual(r.status_code, 413)


class TestMCPOverHTTP(HTTPBase):
    def test_initialize_and_list_tools(self):
        r = self.post(INIT)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["result"]["serverInfo"]["name"], "gloria")
        tools = {t["name"] for t in self.post(rpc("tools/list", id_=2)).json()["result"]["tools"]}
        self.assertEqual(tools, {"resolve_asset", "compare_wrappers", "ticker_lookalikes"})

    def test_resolve_asset_over_http_and_credits_are_counted(self):
        out = self.call_tool("resolve_asset", {"query": "USDS"})
        self.assertEqual(out["decision"], "ANSWER")
        self.assertEqual(out["answer"]["id"], 33039)
        self.assertGreater(self.budget.status()["credits_spent_today_utc"], 0)

    def test_overlong_input_rejected_before_any_cmc_call(self):
        out = self.call_tool("resolve_asset", {"query": "x" * 300})
        self.assertTrue(out["input_error"])
        self.assertEqual(self.budget.status()["credits_spent_today_utc"], 0)


class TestBudgetExhausted(HTTPBase):
    budget_limit = 1

    def test_tools_stop_with_error_once_budget_is_spent(self):
        self.call_tool("resolve_asset", {"query": "USDS"})          # spends >= 1 credit
        out = self.call_tool("resolve_asset", {"query": "EURC"})
        self.assertEqual(out["decision"], "ERROR")
        self.assertIn("Do not state any price", out["agent_note"])


class TestRateLimit(HTTPBase):
    per_minute = 3

    def test_fourth_request_in_a_minute_gets_429(self):
        codes = [self.post(INIT).status_code for _ in range(4)]
        self.assertEqual(codes[:3], [200, 200, 200])
        self.assertEqual(codes[3], 429)


class TestUnits(unittest.TestCase):
    def test_rate_window_slides(self):
        rl = http_app.RateLimiter(2)
        self.assertTrue(rl.allow("a", 0)[0])
        self.assertTrue(rl.allow("a", 1)[0])
        self.assertFalse(rl.allow("a", 2)[0])
        self.assertTrue(rl.allow("b", 2)[0])       # other clients unaffected
        self.assertTrue(rl.allow("a", 61)[0])      # window moved on

    def test_refuses_to_start_without_token(self):
        with mock.patch.dict(os.environ, {"GLORIA_ACCESS_TOKEN": "", "CMC_API_KEY": "k"}):
            with self.assertRaises(SystemExit) as e:
                http_app.serve(mcp_server.server, http_app.CreditBudget(), "127.0.0.1", 8000)
        self.assertIn("GLORIA_ACCESS_TOKEN", str(e.exception))


if __name__ == "__main__":
    unittest.main()
