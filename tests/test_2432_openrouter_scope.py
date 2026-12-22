"""Isolate an upstream model denial without poisoning provider auth or retrying it."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from telegram_autopilot.secrets_store import SecretConfig
from telegram_autopilot.v2 import provider_api as api
from telegram_autopilot.v2.ai_gateway import AIGateway, _failure_meta
from telegram_autopilot.v2.domain import ProviderState
from telegram_autopilot.v2.storage import V2Store

HOST = "openrouter.ai"
MODEL = "inclusionai/ling-3.0-flash"
NEXT = "other-reviewed-model"

def wrapped(message="Model not allowed", code="Forbidden", raw_string=True):
    raw = {"error": {"message": message, "type": code, "code": code}}
    return json.dumps({"error": {
        "message": "Provider returned error", "code": 502,
        "metadata": {"raw": json.dumps(raw) if raw_string else raw}
    }})

def denied():
    return api._classify_http(502, wrapped(), {}, host=HOST)

class Scope(unittest.TestCase):
    def test_exact_operator_502_envelope(self):
        for raw_string in (True, False):
            err = api._classify_http(502, wrapped(raw_string=raw_string), {}, host=HOST)
            self.assertEqual(err.kind, "model_access")
            self.assertEqual(err.status, 502)
            self.assertEqual(_failure_meta(err), (ProviderState.MODEL_UNSUPPORTED, 21600, "model"))

    def test_arbitrary_502_text_cannot_block_provider(self):
        for detail in (wrapped("Unauthorized"), wrapped("Invalid API key"),
                       wrapped("Forbidden"), wrapped("Account is missing"),
                       '{"error":"Forbidden"}', 'upstream: credentials/access rejected',
                       '{"error":{"metadata":{"raw":"broken Forbidden"}}}'):
            err = api._classify_http(502, detail, {}, host=HOST)
            self.assertEqual(_failure_meta(err), (ProviderState.NETWORK_DOWN, 60, "model"), detail)
        self.assertEqual(_failure_meta(api.ProviderAPIError("HTTP 502: upstream Forbidden", kind="temporary", status=502))[2], "model")

    def test_nested_recognition_requires_correct_host_and_envelope(self):
        for host in ("", "api.groq.com"):
            self.assertEqual(api._classify_http(502, wrapped(), {}, host=host).kind, "temporary")
        self.assertEqual(api._classify_http(502, wrapped(code="unknown"), {}, host=HOST).kind, "temporary")
        self.assertEqual(api._classify_http(503, wrapped(), {}, host=HOST).kind, "temporary")

    def test_real_auth_still_fail_closed(self):
        for status, body in ((401, "unauthorized"), (403, "Forbidden"),
                             (403, "access denied for account"), (403, wrapped())):
            self.assertEqual(_failure_meta(api._classify_http(status, body, {}, host=HOST)),
                             (ProviderState.AUTH_ERROR, 1800, "provider"))
        self.assertEqual(_failure_meta(api.ProviderAPIError("login required", kind="auth"))[2], "provider")

    def test_http_transport_no_retry_on_model_denial(self):
        error = HTTPError("https://openrouter.ai/api/v1/chat/completions", 502,
                          "Bad Gateway", {}, io.BytesIO(wrapped().encode()))
        opener = Mock()
        opener.open.side_effect = error
        with patch("telegram_autopilot.free_vpn_transport.release_enabled",return_value=False), \
             patch("telegram_autopilot.adaptive_transport.approved_local_proxy",return_value=False), \
             patch.object(api, "build_opener", return_value=opener), \
             patch.object(api, "_pace_host"), patch.object(api.time, "sleep") as sleep:
            with self.assertRaises(api.ProviderAPIError) as exc:
                api._request_json("https://openrouter.ai/api/v1/chat/completions",payload={})
            self.assertEqual(exc.exception.kind, "model_access")
            self.assertEqual(opener.open.call_count, 1)
            sleep.assert_not_called()

    def test_adaptive_transport_has_same_classification(self):
        result = SimpleNamespace(status=502, headers={}, body=wrapped().encode())
        with patch("telegram_autopilot.free_vpn_transport.release_enabled", return_value=True), \
             patch("telegram_autopilot.adaptive_transport.eligible", return_value=True), \
             patch("telegram_autopilot.network.fetch_url", return_value=result) as fetch, \
             patch.object(api, "_pace_host"):
            with self.assertRaises(api.ProviderAPIError) as exc:
                api._request_json("https://openrouter.ai/api/v1/chat/completions",payload={})
            self.assertEqual(exc.exception.kind, "model_access")
            fetch.assert_called_once()

    def test_failed_completion_isolates_only_model(self):
        with tempfile.TemporaryDirectory() as temp:
            g = AIGateway(V2Store(Path(temp)/"fixture.db"))
            g._mark_success("openrouter", NEXT, NEXT)
            state, scope = g._mark_model_failure("openrouter", MODEL, denied())
            self.assertEqual((state,scope), (ProviderState.MODEL_UNSUPPORTED,"model"))
            self.assertTrue(g._model_blocked("openrouter", MODEL))
            self.assertFalse(g._provider_blocked("openrouter"))
            self.assertFalse(g._model_blocked("openrouter", NEXT))
            self.assertEqual(g._health_map()["openrouter"].state, ProviderState.HEALTHY)

    def test_health_probe_tries_next_reviewed_model(self):
        with tempfile.TemporaryDirectory() as temp:
            g = AIGateway(V2Store(Path(temp)/"fixture.db"))
            slots = [SimpleNamespace(model=MODEL),SimpleNamespace(model=NEXT)]
            with patch.object(g,"_configured", return_value=True), \
                 patch.object(g,"_provider_slots",return_value=slots), \
                 patch.object(g,"_openrouter_budget_status",return_value=(True,"")), \
                 patch.object(g,"_call_slot",side_effect=[denied(),("OK",NEXT,"fixture",1,1,2)]) as call, \
                 patch.object(g.store,"wake_blocked",return_value=1) as wake:
                health = g._probe_provider("openrouter",SimpleNamespace())
                self.assertEqual(health.state,ProviderState.HEALTHY)
                self.assertEqual(health.model,NEXT)
                self.assertEqual(call.call_count,2)
                self.assertTrue(g._model_blocked("openrouter",MODEL))
                self.assertFalse(g._provider_blocked("openrouter"))
                wake.assert_called_once()

def live_envelope():
    """Operator ai.log 2026-12-22 19:23:35 (2.4.31), request/trace ids replaced."""
    raw = {"error": {"message": "Model not allowed", "type": "Forbidden", "code": "Forbidden"},
           "trace_id": "0" * 32, "request_id": "00000000-0000-0000-0000-000000000000"}
    return {"error": {"message": "Provider returned error", "code": 502,
                      "metadata": {"raw": json.dumps(raw, separators=(",", ":")),
                                   "provider_name": "Ant Digital", "is_byok": False}}}

class LiveRouting(unittest.TestCase):
    """Real HTTP classification and real routing loops; only the socket is faked."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.g = AIGateway(V2Store(Path(self.temp.name)/"fixture.db"))
        self.cfg = SecretConfig(ai_mode="openrouter", openrouter_api_key="fixture",
                                openrouter_models=[MODEL, NEXT])
        self.sent = []
        self.outage = False
        opener = Mock()
        opener.open.side_effect = self.reply
        for patcher in (
            patch("telegram_autopilot.free_vpn_transport.release_enabled", return_value=False),
            patch("telegram_autopilot.adaptive_transport.approved_local_proxy", return_value=False),
            patch("telegram_autopilot.v2.ai_gateway.load_secrets", return_value=self.cfg),
            patch.object(api, "build_opener", return_value=opener),
            patch.object(api, "_pace_host"), patch.object(api.time, "sleep"),
            patch.object(self.g, "_runtime_slots", return_value=[]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def reply(self, request, **_kwargs):
        model = json.loads(request.data)["model"]
        self.sent.append(model)
        if self.outage:
            raise HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b"{}"))
        if model == MODEL:
            raise HTTPError(request.full_url, 502, "Bad Gateway", {},
                            io.BytesIO(json.dumps(live_envelope()).encode()))
        body = json.dumps({"model": model, "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                           "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}]})
        response = Mock(status=200, headers={"content-type": "application/json"})
        response.read.side_effect = [body.encode(), b""]
        response.__enter__ = lambda value: value
        response.__exit__ = lambda *_args: False
        return response

    def ask(self):
        return self.g.run("rules\nSOURCE:\nfixture", validator=json.loads, json_mode=True, purpose="reader_gate")

    def test_same_task_continues_on_the_next_allowed_model(self):
        self.assertEqual(self.ask().model, NEXT)
        self.assertEqual(self.sent, [MODEL, NEXT])
        self.assertFalse(self.g._provider_blocked("openrouter"))
        # The next article goes straight to the allowed model.
        self.sent.clear()
        self.assertEqual(self.ask().model, NEXT)
        self.assertEqual(self.sent, [NEXT])

    def test_startup_probe_reaches_the_allowed_model(self):
        # 2.4.31 stopped here on every probe: no OpenRouter answers after startup.
        health = self.g._probe_provider("openrouter", self.cfg)
        self.assertEqual((health.state, self.sent), (ProviderState.HEALTHY, [MODEL, NEXT]))

    def test_confirmed_credential_error_still_blocks_the_provider(self):
        self.outage = True
        with self.assertRaises(Exception):
            self.ask()
        self.assertEqual(self.sent, [MODEL])
        self.assertTrue(self.g._provider_blocked("openrouter"))

if __name__ == "__main__":
    unittest.main()
