"""2.4.35: a dropped VPN link is reconnected inside the request that finds it dead, and a
VPN that is not back yet never counts as a rejected OpenRouter key.

Real routing, classification and transport; only sockets, relays and the clock are faked.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from telegram_autopilot import free_vpn_transport as native
from telegram_autopilot import network
from telegram_autopilot.free_vpn import RelayAdmissionError
from telegram_autopilot.secrets_store import SecretConfig
from telegram_autopilot.v2 import provider_api as api
from telegram_autopilot.v2.ai_gateway import AIGateway, _failure_meta
from telegram_autopilot.v2.domain import ProviderState
from telegram_autopilot.v2.storage import V2Store

MODEL = "inclusionai/ling-3.0-flash"
NEXT = "other-reviewed-model"
EDGE_REFUSAL = b'{"error":"Access denied by security policy."}'
JSON = {"content-type": "application/json"}

class Link:
    def __init__(self):
        self.interface, self._owned = "vpn", True

    def close(self):
        self.interface, self._owned = None, False

class DroppedVPN(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.g = AIGateway(V2Store(Path(temp.name)/"fixture.db"))
        self.cfg = SecretConfig(ai_mode="openrouter", openrouter_api_key="fixture",
                                openrouter_models=[MODEL, NEXT])
        self.now, self.alive, self.relays, self.refusal = 0, False, True, EDGE_REFUSAL
        self.sent, self.direct = [], []
        transport = native.NativeVPNTransport(self.send_directly, enabled=lambda: True, connector=self.connect,
                                              fetch=self.send, clock=lambda: self.now)
        self.addCleanup(transport.close)
        for patcher in (
            patch.object(native, "release_enabled", return_value=True),
            patch.object(network, "_native_vpn_transport", transport),
            patch("telegram_autopilot.v2.ai_gateway.load_secrets", return_value=self.cfg),
            patch.object(api, "build_opener", side_effect=AssertionError("Unexpected legacy dispatch")),
            patch.object(api, "_pace_host"),
            patch.object(self.g, "_runtime_slots", return_value=[]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def connect(self):
        if not self.relays:
            raise RelayAdmissionError(("attempt 1: CONNECT / RAS_809",))
        self.alive = True
        return Link()

    def send(self, _interface, url, **kwargs):
        if not self.alive:
            raise native.NativeRequestError("VPN_TLS openrouter.ai ip1:OSError", request_sent=False)
        if kwargs.get("method") != "POST":
            return native.NativeResponse(200, JSON, b'{"data":[]}', url)
        model = json.loads(kwargs["body"])["model"]
        self.sent.append(model)
        body = {"model": model, "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}]}
        return native.NativeResponse(200, JSON, json.dumps(body).encode(), url)

    def send_directly(self, url, **kwargs):
        if kwargs.get("method") == "POST":
            self.direct.append(json.loads(kwargs["body"])["model"])
        return native.NativeResponse(403, JSON, self.refusal, url)

    def ask(self):
        return self.g.run("rules\nSOURCE:\nfixture", validator=json.loads, json_mode=True, purpose="reader_gate")

    def test_article_after_a_drop_is_answered_over_a_new_link(self):
        first = self.ask().model
        self.alive = False
        self.assertEqual(self.ask().model, first)
        self.assertEqual(self.sent, [first, first])
        self.assertEqual(self.direct, [])
        self.assertEqual(self.g._health_map()["openrouter"].state, ProviderState.HEALTHY)

    def test_vpn_that_is_not_back_yet_costs_one_task_not_half_an_hour(self):
        first = self.ask().model
        self.alive = self.relays = False
        with self.assertRaises(Exception):
            self.ask()
        self.assertEqual(self.direct, [first])   # no other model over the same dead route
        self.assertFalse(self.g._provider_blocked("openrouter"))
        self.now, self.relays = 90, True
        self.assertIn(self.ask().model, {MODEL, NEXT})
        self.assertEqual(len(self.direct), 1)
        self.assertEqual(self.g._health_map()["openrouter"].state, ProviderState.HEALTHY)

    def test_health_check_names_the_vpn_and_asks_only_once(self):
        self.relays = False
        health = self.g._probe_provider("openrouter", self.cfg)
        self.assertEqual(health.state, ProviderState.NETWORK_DOWN)
        self.assertIn("VPN для OpenRouter ще не підключився", health.detail)
        self.assertEqual(len(self.direct), 1)

    def test_refusal_by_the_api_itself_still_stops_the_provider(self):
        self.relays, self.refusal = False, b'{"error":{"message":"Key is disabled","code":403}}'
        with self.assertRaises(Exception):
            self.ask()
        self.assertEqual(len(self.direct), 1)
        self.assertTrue(self.g._provider_blocked("openrouter"))

    def test_pause_is_short_and_covers_all_openrouter_models_of_the_task(self):
        error = api.ProviderAPIError("VPN для OpenRouter ще не підключився; наступна спроба за 45 с", kind="vpn_down")
        self.assertEqual(_failure_meta(error), (ProviderState.NETWORK_DOWN, 60, "provider"))

if __name__ == "__main__":
    unittest.main()
