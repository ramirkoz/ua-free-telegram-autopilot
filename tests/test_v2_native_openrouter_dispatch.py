"""Exercise the actual V2 provider boundary, using the shared native transport."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from telegram_autopilot import network
from telegram_autopilot import free_vpn_transport as native
from telegram_autopilot.v2 import provider_api

URL = "https://openrouter.ai/api/v1/chat/completions"

class V2NativeDispatchTests(unittest.TestCase):
    def invoke(self, *, status=200, fail=False):
        calls = []
        session = SimpleNamespace(interface=object(), close=lambda: None)
        def connect():
            calls.append("connect")
            return session
        def request(interface, url, **kw):
            self.assertIs(interface, session.interface)
            self.assertEqual(url, URL)
            self.assertEqual(kw["headers"]["Authorization"], "Bearer test-key")
            self.assertEqual(json.loads(kw["body"]), {"model":"test-model","messages":[]})
            self.assertEqual(kw["method"], "POST")
            calls.append("post")
            if fail:
                raise native.NativeRequestError("ambiguous", request_sent=True)
            envelope = {"choices":[{"message":{"content":"test"}}], "usage":{"cost":0.01}} if status==200 else {"error":{"message":"access denied"}}
            return native.NativeResponse(status, {}, json.dumps(envelope).encode(), url)
        transport = native.NativeVPNTransport(lambda *a, **kw: self.fail("Unexpected direct replay"), enabled=lambda: True, connector=connect, fetch=request)
        try:
            with patch.object(native, "release_enabled", return_value=True), patch.object(network, "_native_vpn_transport", transport), patch.object(provider_api, "_pace_host"), patch.object(provider_api, "build_opener", side_effect=AssertionError("Unexpected legacy dispatch")):
                if status >= 400 or fail:
                    with self.assertRaises(provider_api.ProviderAPIError) as result:
                        provider_api._request_json(URL, headers={"Authorization":"Bearer test-key"}, payload={"model":"test-model","messages":[]})
                    self.assertEqual(result.exception.kind, "network" if fail else "auth")
                    if fail:
                        self.assertTrue(result.exception.request_sent)
                else:
                    status_code, _, parsed = provider_api._request_json(URL, headers={"Authorization":"Bearer test-key"}, payload={"model":"test-model","messages":[]})
                    self.assertEqual(status_code, 200)
                    self.assertEqual(parsed["usage"]["cost"], 0.01)
            self.assertEqual(calls, ["connect", "post"])
        finally:
            transport.close()

    def test_real_v2_boundary_routes_openrouter(self):
        self.invoke()

    def test_refusal_not_replayed(self):
        self.invoke(status=403)

    def test_ambiguous_completion_not_replayed(self):
        self.invoke(fail=True)

if __name__ == "__main__":
    unittest.main()
