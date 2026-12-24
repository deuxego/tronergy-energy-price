"""Tests for sdk/tronergy.py.

Run:  python3 sdk/tests/test_client.py      (from the repo root)

* LivePriceTests   — calls the real public endpoints (skipped when offline).
* MockRelayTests   — runs every keyed method against a local HTTP server that mirrors the
                     documented paths, headers and body fields. No account key needed and
                     nothing is sent to the real relay API.
"""

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tronergy import Tronergy, TronergyError  # noqa: E402

LOG = []
STATE = {"polls": 0, "rate_429": 1}


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, obj, extra=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _record(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        LOG.append({"method": self.command, "path": self.path,
                    "key": self.headers.get("x-api-key"),
                    "content_type": self.headers.get("content-type"), "body": body})
        return body

    def do_GET(self):
        self._record()
        if self.path.startswith("/api/chain_relayers/portal/providers"):
            return self._send(200, {"ok": True, "providers": [
                {"providerKey": "tron", "modes": [{"chain": "tron", "mode": "delegate_energy"}]}]})
        if self.path.startswith("/api/gas_tank/portal/balance"):
            return self._send(200, {"ok": True, "chain": "tron", "environment": "live", "currency": "TRX",
                                    "available": "125.5", "inflight": "2.95", "total": "128.45"})
        if "/operations/" in self.path:
            STATE["polls"] += 1
            done = STATE["polls"] >= 2
            return self._send(200, {"ok": True, "operation": {
                "id": self.path.rsplit("/", 1)[-1],
                "status": "completed" if done else "executing",
                "txHash": "c0ffee" if done else None,
                "actualFee": "1.48" if done else None}})
        if self.path.startswith("/api/chain_relayers/portal/operations"):
            return self._send(200, {"ok": True, "operations": [], "total": 0,
                                    "page": 1, "pageSize": 20, "totalPages": 0})
        if "/batch/" in self.path:
            return self._send(200, {"ok": True, "batch": {"id": "b1", "status": "dispatched"},
                                    "items": [], "failures": []})
        if self.path.startswith("/api/chain_relayers/portal/stream"):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for chunk in [
                'data: {"id":"chain_relayers.operation.progressed","payload":{"operationId":"op1","status":"executing"},"timestamp":1}\n\n',
                ':heartbeat\n\n',
                'data: {"id":"chain_relayers.operation.completed","payload":{"operationId":"op1","status":"completed","txHash":"c0ffee"},"timestamp":2}\n\n',
                'data: {"id":"chain_relayers.operation.progressed","payload":{"operationId":"op1","status":"late"},"timestamp":3}\n\n',
            ]:
                self.wfile.write(chunk.encode())
                self.wfile.flush()
            return
        return self._send(404, {"ok": False, "error": "Not found"})

    def do_POST(self):
        body = self._record()
        if self.path.startswith("/api/chain_relayers/portal/estimate"):
            if STATE["rate_429"]:
                STATE["rate_429"] = 0
                return self._send(429, {"ok": False, "error": "RATE_LIMITED"}, extra={"Retry-After": "0"})
            return self._send(200, {"ok": True, "mode": body["mode"], "estimatedCostNative": "2.950000",
                                    "quoteId": "q-1", "quoteExpiresAt": "2026-12-16T21:30:30.000Z"})
        if self.path.startswith("/api/chain_relayers/portal/execute"):
            if body["payload"].get("target_address") == "TRevert":
                return self._send(422, {"ok": False, "error": "SIMULATION_REVERTED",
                                        "message": "The transaction would revert",
                                        "hint": "Fund the sender first"})
            return self._send(202, {"ok": True, "operationId": "op1", "status": "pending",
                                    "estimate": {"estimatedCostNative": "2.950000"}})
        if self.path.startswith("/api/chain_relayers/portal/batch"):
            if self.path.endswith("/retry"):
                return self._send(202, {"ok": True, "batchId": "b1", "retried": [{"index": 1}]})
            return self._send(202, {"ok": True, "batchId": "b1", "status": "accepted",
                                    "itemCount": len(body["items"])})
        return self._send(404, {"ok": False, "error": "Not found"})


class LivePriceTests(unittest.TestCase):
    """Public endpoints, no key. Skipped automatically when the network is unavailable."""

    def setUp(self):
        self.tg = Tronergy()

    def test_price(self):
        try:
            p = self.tg.price()
        except TronergyError as e:
            self.skipTest(f"network unavailable: {e}")
        self.assertTrue(p["ok"])
        self.assertEqual(p["energy"], 65000)
        self.assertGreater(float(p["priceTrx"]), 0)
        self.assertIn("quotedAt", p)

    def test_price_history_and_cheapest(self):
        try:
            c = self.tg.cheapest_hours(hours=168)
        except TronergyError as e:
            self.skipTest(f"network unavailable: {e}")
        self.assertEqual(len(c["hourly"]), 24)
        self.assertIsNotNone(c["cheapest_hour"])
        self.assertIsNotNone(c["cheapest_window"])
        self.assertLessEqual(c["cheapest_hour"]["avg_trx"], c["dearest_hour"]["avg_trx"])


class MockRelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), MockHandler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        LOG.clear()
        STATE.update(polls=0, rate_429=1)
        self.tg = Tronergy("omk_test.<secret>", base_url=self.base, max_retries=2)

    def test_auth_header_on_every_keyed_call(self):
        self.tg.modes()
        self.tg.balance()
        self.assertEqual({r["key"] for r in LOG}, {"omk_test.<secret>"})

    def test_key_required_locally(self):
        with self.assertRaises(TronergyError) as cm:
            Tronergy(base_url=self.base).get_operation("op1")
        self.assertEqual(cm.exception.code, "MISSING_API_KEY")

    def test_estimate_retries_429_and_returns_quote(self):
        est = self.tg.estimate("delegate_energy", {"target_address": "TJ", "token": "USDT",
                                                   "operation": "transfer"}, environment="live")
        self.assertEqual(est["quoteId"], "q-1")
        self.assertEqual([r["path"] for r in LOG].count("/api/chain_relayers/portal/estimate"), 2)
        self.assertEqual(LOG[0]["content_type"], "application/json")

    def test_execute_body_fields_and_idempotency(self):
        op = self.tg.delegate_energy("TJ", 65000, environment="live", quote_id="q-1", priority="cheap")
        self.assertEqual(op["operationId"], "op1")
        body = LOG[-1]["body"]
        self.assertEqual(LOG[-1]["path"], "/api/chain_relayers/portal/execute")
        self.assertEqual(body["payload"], {"target_address": "TJ", "energy_amount": 65000,
                                           "duration_seconds": 3600})
        self.assertEqual(body["environment"], "live")
        self.assertEqual(body["quoteId"], "q-1")
        self.assertEqual(body["priority"], "cheap")
        self.assertRegex(body["idempotencyKey"], r"^[0-9a-f-]{36}$")
        self.assertNotIn("sync", body)
        first = body["idempotencyKey"]
        self.tg.delegate_energy("TJ", 65000, environment="live")
        self.assertNotEqual(LOG[-1]["body"]["idempotencyKey"], first)   # fresh key per relay

    def test_default_bodies_use_live_and_never_sandbox(self):
        STATE["rate_429"] = 0
        payload = {"target_address": "T", "energy_amount": 65000, "duration_seconds": 3600}
        self.tg.estimate("delegate_energy", payload)
        self.tg.execute("delegate_energy", payload)
        self.tg.delegate_energy("T", 65000)
        self.tg.sponsored_broadcast({"txID": "x"})
        self.tg.submit_batch("delegate_energy", [{"payload": payload}])
        self.assertEqual(len(LOG), 5)
        for request in LOG:
            self.assertEqual(request["body"]["environment"], "live", request["path"])
            self.assertNotIn("sandbox", json.dumps(request["body"]))

    def test_sponsored_broadcast_payload(self):
        self.tg.sponsored_broadcast({"txID": "x", "raw_data": {}, "raw_data_hex": "00",
                                     "signature": ["s"]}, environment="live", sync=True,
                                    sync_timeout_ms=8000)
        body = LOG[-1]["body"]
        self.assertEqual(body["mode"], "sponsored_broadcast")
        self.assertEqual(body["payload"]["signed_tx"]["txID"], "x")
        self.assertTrue(body["sync"])
        self.assertEqual(body["syncTimeoutMs"], 8000)

    def test_error_mapping(self):
        with self.assertRaises(TronergyError) as cm:
            self.tg.delegate_energy("TRevert", 65000)
        e = cm.exception
        self.assertEqual((e.status, e.code), (422, "SIMULATION_REVERTED"))
        self.assertEqual(e.hint, "Fund the sender first")

    def test_wait_polls_to_final_status(self):
        op = self.tg.wait("op1", interval=0.01)
        self.assertEqual(op["status"], "completed")
        self.assertEqual(op["txHash"], "c0ffee")

    def test_batch_paths(self):
        self.assertEqual(self.tg.submit_batch("delegate_energy", [
            {"payload": {"target_address": "T1", "energy_amount": 65000}}], environment="live")["itemCount"], 1)
        self.assertRegex(LOG[-1]["body"]["batchIdempotencyKey"], r"^[0-9a-f-]{36}$")
        self.assertEqual(self.tg.get_batch("b1")["batch"]["status"], "dispatched")
        self.assertEqual(self.tg.retry_batch("b1")["retried"], [{"index": 1}])
        self.assertIsNone(LOG[-1]["body"])          # retry sends no body

    def test_list_operations_query(self):
        self.tg.list_operations(status="failed", environment="live", page_size=50)
        self.assertIn("status=failed", LOG[-1]["path"])
        self.assertIn("pageSize=50", LOG[-1]["path"])

    def test_stream_stops_at_final_event(self):
        events = list(self.tg.stream("op1"))
        self.assertEqual([e["id"] for e in events],
                         ["chain_relayers.operation.progressed", "chain_relayers.operation.completed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
