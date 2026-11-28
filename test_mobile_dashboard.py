import json
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from mobile_dashboard import start_mobile_dashboard


class MobileDashboardTests(unittest.TestCase):
    def setUp(self):
        self.handle = start_mobile_dashboard(lambda: {
            "brain": "RUNNING",
            "model": "test-model",
            "provider": "local",
            "requests": 4,
            "successes": 3,
            "failures": 1,
            "memory_total": 7,
            "memory_categories": {"facts": 7},
            "task_total": 2,
            "task_statuses": {"pending": 1, "active": 1},
            "tools_total": 10,
            "tools_enabled": 8,
            "local_processes": ["llama-server-8085"],
            "mcp_alive": True,
            "candidate_count": 0,
            "private_memory_text": "DO_NOT_EXPOSE",
            "api_key": "DO_NOT_EXPOSE",
        })
        parsed = urlsplit(self.handle.url)
        self.base = f"http://127.0.0.1:{parsed.port}"
        self.token = parse_qs(parsed.query)["token"][0]

    def tearDown(self):
        self.handle.stop()

    def test_home_page_requires_token_and_sets_security_headers(self):
        with urlopen(self.handle.url, timeout=3) as response:
            body = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("Personal AI Brain", body)
            self.assertIn("Content-Security-Policy", response.headers)
            self.assertEqual(response.headers.get("Cache-Control"), "no-store")
            self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base + "/", timeout=3)
        self.assertEqual(error.exception.code, 403)

    def test_api_returns_allowlisted_status_only(self):
        url = self.base + "/api/status?token=" + self.token
        with urlopen(url, timeout=3) as response:
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["brain"], "RUNNING")
            self.assertEqual(payload["memory_total"], 7)
            self.assertNotIn("private_memory_text", payload)
            self.assertNotIn("api_key", payload)

    def test_wrong_host_is_rejected(self):
        url = self.base + "/api/status?token=" + self.token
        request = Request(url, headers={"Host": "attacker.example"})
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=3)
        self.assertEqual(error.exception.code, 403)

    def test_write_methods_are_not_supported(self):
        url = self.base + "/api/status?token=" + self.token
        request = Request(url, data=b"", method="POST")
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=3)
        self.assertEqual(error.exception.code, 405)

    def test_server_refuses_non_loopback_binding(self):
        with self.assertRaisesRegex(ValueError, "DASHBOARD_LOOPBACK_ONLY"):
            start_mobile_dashboard(lambda: {}, host="0.0.0.0")

    def test_stop_is_idempotent(self):
        self.handle.stop()
        self.handle.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
