import json
import unittest
from unittest import mock

import brain
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from mobile_dashboard import start_mobile_dashboard


class MobileDashboardTests(unittest.TestCase):
    def setUp(self):
        self.handle = start_mobile_dashboard(lambda: {
            "brain": "RUNNING",
            "model": "sk-or-v1-123456789012345678901234",
            "provider": "local",
            "selected_model": "gemini-3.6-flash",
            "selection_mode": "MANUAL",
            "selected_layer": "GEMINI",
            "requests": 4,
            "successes": 3,
            "failures": 1,
            "memory_total": 7,
            "memory_categories": {"facts": 7, "PRIVATE_CATEGORY": 9},
            "task_total": 2,
            "task_statuses": {"pending": 1, "active": 1},
            "task_priorities": {"critical": 1},
            "tools_total": 10,
            "tools_enabled": 8,
            "local_processes": ["/storage/emulated/0/private/model.gguf", "qwen3"],
            "mcp_alive": True,
            "candidate_count": 0,
            "private_memory_text": "DO_NOT_EXPOSE",
            "api_key": "DO_NOT_EXPOSE",
        })
        parsed = urlsplit(self.handle.url)
        self.base = f"http://127.0.0.1:{parsed.port}"
        self.token = parse_qs(parsed.fragment)["token"][0]

    def tearDown(self):
        self.handle.stop()

    def _api_request(self, path="/api/status", **headers):
        request_headers = {"Authorization": f"Bearer {self.token}"}
        request_headers.update(headers)
        return Request(self.base + path, headers=request_headers)

    def test_url_keeps_token_in_fragment_not_request_query(self):
        parsed = urlsplit(self.handle.url)
        self.assertEqual(parsed.query, "")
        self.assertTrue(parsed.fragment.startswith("token="))
        self.assertGreaterEqual(len(self.token), 40)
        self.assertNotIn(self.token, repr(self.handle))
        self.assertNotIn(self.handle.url, repr(self.handle))

    def test_home_page_is_static_and_sets_nonce_csp_security_headers(self):
        with urlopen(self.handle.url, timeout=3) as response:
            body = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("Personal AI Brain", body)
            self.assertIn("location.hash", body)
            self.assertIn("history.replaceState", body)
            self.assertIn('"Authorization": "Bearer " + token', body)
            self.assertNotIn("location.search", body)
            csp = response.headers.get("Content-Security-Policy", "")
            self.assertIn("script-src 'nonce-", csp)
            self.assertNotIn("script-src 'unsafe-inline'", csp)
            self.assertEqual(response.headers.get("Cache-Control"), "no-store")
            self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
            self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
            self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))

    def test_api_requires_authorization_header_not_query_token(self):
        with urlopen(self._api_request(), timeout=3) as response:
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 200)
            self.assertEqual(payload["brain"], "RUNNING")
            self.assertEqual(payload["memory_total"], 7)
            self.assertEqual(payload["memory_categories"], {"facts": 7})
            self.assertEqual(payload["model"], "скрыта")
            self.assertEqual(payload["selected_model"], "gemini-3.6-flash")
            self.assertEqual(payload["selection_mode"], "MANUAL")
            self.assertEqual(payload["selected_layer"], "GEMINI")
            self.assertEqual(payload["local_processes"], ["qwen3"])
            self.assertNotIn("private_memory_text", payload)
            self.assertNotIn("api_key", payload)
            self.assertNotIn("PRIVATE_CATEGORY", repr(payload))
            self.assertNotIn("/storage/emulated/0", repr(payload))
            self.assertNotIn("sk-or-v1-", repr(payload))
            self.assertEqual(response.headers.get("Cache-Control"), "no-store")

        with self.assertRaises(HTTPError) as missing:
            urlopen(self.base + "/api/status", timeout=3)
        self.assertEqual(missing.exception.code, 403)

        with self.assertRaises(HTTPError) as query_token:
            urlopen(
                self.base + "/api/status?token=" + self.token,
                timeout=3,
            )
        self.assertEqual(query_token.exception.code, 403)

    def test_wrong_host_is_rejected(self):
        request = self._api_request(Host="attacker.example")
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=3)
        self.assertEqual(error.exception.code, 403)

    def test_cross_origin_and_cross_site_requests_are_rejected(self):
        for headers in (
            {"Origin": "http://attacker.example"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            with self.subTest(headers=headers):
                request = self._api_request(**headers)
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 403)

    def test_write_and_preflight_methods_are_not_supported(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                request = Request(
                    self.base + "/api/status",
                    headers={"Authorization": f"Bearer {self.token}"},
                    data=b"" if method != "OPTIONS" else None,
                    method=method,
                )
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 405)

    def test_server_refuses_non_loopback_binding_and_invalid_port(self):
        with self.assertRaisesRegex(ValueError, "DASHBOARD_LOOPBACK_ONLY"):
            start_mobile_dashboard(lambda: {}, host="0.0.0.0")
        with self.assertRaisesRegex(ValueError, "INVALID_DASHBOARD_PORT"):
            start_mobile_dashboard(lambda: {}, port="8080")

    def test_snapshot_provider_must_be_callable(self):
        with self.assertRaisesRegex(ValueError, "DASHBOARD_SNAPSHOT_PROVIDER_REQUIRED"):
            start_mobile_dashboard(None)

    def test_stop_is_idempotent(self):
        self.handle.stop()
        self.handle.stop()
        self.assertFalse(self.handle.thread.is_alive())
        self.assertEqual(self.handle.server.auth_token, "")
        self.assertEqual(self.handle.url, "")

    def test_cli_start_is_idempotent_and_stop_clears_handle(self):
        class FakeThread:
            def is_alive(self):
                return True

        class FakeHandle:
            url = "http://127.0.0.1:12345/#token=test-token"
            thread = FakeThread()

            def __init__(self):
                self.stop_count = 0

            def stop(self):
                self.stop_count += 1

        previous = brain.MOBILE_DASHBOARD_HANDLE
        fake = FakeHandle()
        try:
            brain.MOBILE_DASHBOARD_HANDLE = None
            with mock.patch.object(brain, "start_mobile_dashboard", return_value=fake) as start:
                first = brain.handle_mobile_dashboard_command()
                second = brain.handle_mobile_dashboard_command()
            self.assertTrue(first["running"] and second["running"])
            start.assert_called_once()
            self.assertIs(brain.MOBILE_DASHBOARD_HANDLE, fake)

            stopped = brain.handle_mobile_dashboard_stop_command()
            self.assertFalse(stopped["running"])
            self.assertEqual(fake.stop_count, 1)
            self.assertIsNone(brain.MOBILE_DASHBOARD_HANDLE)
        finally:
            brain.MOBILE_DASHBOARD_HANDLE = previous


if __name__ == "__main__":
    unittest.main(verbosity=2)
