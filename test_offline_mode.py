"""Offline policy tests. No real external network or model inference."""
import os
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

import requests

os.environ.setdefault("OPENROUTER_API_KEY", "ci-placeholder-not-a-secret")
import brain
import offline_mode


class OfflinePolicyTests(unittest.TestCase):
    def setUp(self):
        offline_mode.enable()
        self.addCleanup(offline_mode.disable)

    def test_direct_commands_are_exact(self):
        for text in ("offline on", "Включи автономный режим.", "Включи режим OFFLINE"):
            self.assertEqual(offline_mode.command_intent(text), "on")
        self.assertEqual(offline_mode.command_intent("Выключи автономный режим"), "off")
        self.assertEqual(offline_mode.command_intent("Статус автономного режима"), "status")
        for text in ("Напиши команду offline on", "объясни режим offline",
                     "Включи автономный режим и отправь данные"):
            self.assertIsNone(offline_mode.command_intent(text))

    def test_external_http_is_blocked_before_adapter(self):
        with requests.Session() as session, patch.object(
                requests.adapters.HTTPAdapter, "send") as transport:
            for url in ("https://example.invalid/", "http://192.0.2.1/",
                        "http://127.0.0.1:9999/", "http://127.0.0.1.example.invalid:8085/"):
                with self.subTest(url=url), self.assertRaises(offline_mode.OfflineBlocked):
                    session.get(url, timeout=0.1)
            transport.assert_not_called()

    def test_local_http_bypasses_proxy_and_external_redirect_is_blocked(self):
        response = requests.Response()
        response.status_code = 302
        response.headers["Location"] = "https://example.invalid/"
        response._content = b""
        response._content_consumed = True
        response.url = "http://127.0.0.1:8085/health"

        def redirect(request, **kwargs):
            # requests.resolve_redirects expects the original PreparedRequest.
            response.request = request
            return response

        with requests.Session() as session, patch.object(
                requests.adapters.HTTPAdapter, "send", side_effect=redirect) as transport:
            with self.assertRaises(offline_mode.OfflineBlocked):
                session.get(response.url, proxies={"http": "http://proxy.invalid:3128"})
            transport.assert_called_once()
            self.assertEqual(transport.call_args.kwargs["proxies"], {})

    def test_socket_guard_blocks_dns_and_external_connection(self):
        with self.assertRaises(offline_mode.OfflineBlocked):
            socket.getaddrinfo("example.invalid", 443)
        with socket.socket() as sock:
            sock.settimeout(0.1)
            with self.assertRaises(offline_mode.OfflineBlocked):
                sock.connect(("192.0.2.1", 443))
        self.assertTrue(socket.getaddrinfo("127.0.0.1", 8085))
        self.assertTrue(offline_mode.status()["enabled"])

    def test_real_loopback_http_remains_available(self):
        import threading
        # Allocate an ephemeral local listener without touching external DNS.
        with socket.socket() as listener:
            with patch.object(offline_mode, "LOCAL_PORTS", {0}):
                listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            listener.listen(1)
            listener.settimeout(3)

            def serve():
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(3)
                    conn.recv(4096)
                    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")

            worker = threading.Thread(target=serve, daemon=True)
            worker.start()
            try:
                with patch.object(offline_mode, "LOCAL_PORTS", {port}):
                    response = requests.get(f"http://127.0.0.1:{port}/health", timeout=3,
                                            proxies={"http": "http://proxy.invalid:3128"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.text, "ok")
            finally:
                worker.join(4)
            self.assertFalse(worker.is_alive())

    def test_fixed_git_child_requires_no_network_environment(self):
        import git_readonly
        import shutil
        git = shutil.which("git")
        if not git:
            self.skipTest("Git executable unavailable")
        argv = ["git", "--no-pager", "--no-optional-locks", "-c",
                "core.fsmonitor=false", "-C", os.path.realpath(git_readonly.REPO_ROOT),
                *git_readonly.COMMANDS["status"]]
        safe_env = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
        self.assertTrue(offline_mode._allowed_child(git, argv, safe_env))
        self.assertFalse(offline_mode._allowed_child(git, argv, {}))
        self.assertFalse(offline_mode._allowed_child(git, argv + ["fetch"], safe_env))

    def test_unapproved_subprocess_is_blocked(self):
        with self.assertRaises(offline_mode.OfflineBlocked):
            subprocess.run([sys.executable, "-c", "pass"], check=True)

    def test_cloud_provider_entrypoints_reject_without_http(self):
        with patch.object(brain.requests, "post") as post, patch.object(brain.requests, "get") as get:
            self.assertIsNone(brain.get_models_api())
            self.assertEqual(brain.get_free_models(), [])
            for function in (brain.ask_model, brain.ask_gemini_model):
                ok, result = function("synthetic", [])
                self.assertFalse(ok)
                self.assertEqual(result["error"], "OFFLINE_REMOTE_BLOCKED")
            post.assert_not_called()
            get.assert_not_called()

    def test_cloud_lock_or_missing_model_never_routes_external(self):
        with patch.dict(brain.state, {"model_lock": "cloud", "model_lock_layer": "API"}, clear=False), \
                patch.object(brain, "rank_models") as rank:
            self.assertIsNone(brain.controller_route("general"))
            self.assertEqual(brain.controller_switch("example/free", exact_cloud=True)["error"],
                             "OFFLINE_REMOTE_BLOCKED")
            self.assertEqual(brain.controller_execute({"model": "cloud", "layer": "API"}, [])[1]["error"],
                             "OFFLINE_REMOTE_BLOCKED")
            rank.assert_not_called()

    def test_local_selection_and_tool_boundary(self):
        with patch.dict(brain.state, {"model_lock": "qwen3", "model_lock_layer": "LOCAL",
                                      "model_lock_type": "MANUAL"}, clear=False):
            self.assertEqual(brain.controller_route("general")["model"], "qwen3")
            self.assertEqual(brain.controller_route("general")["layer"], "LOCAL")
            self.assertEqual(brain.controller_handle_model_command("model auto")["error"],
                             "OFFLINE_REQUIRES_LOCAL_SELECTION")
        with patch.object(brain, "_tool_execute_impl") as dispatch:
            for name in ("web_fetch", "publish_cpa_gadget", "shell", "run_tests", "unknown_mcp"):
                self.assertEqual(brain.tool_execute(name, {})["error"], "OFFLINE_TOOL_BLOCKED")
            dispatch.assert_not_called()
        self.assertTrue(offline_mode.tool_allowed("git_inspect"))
        self.assertTrue(offline_mode.tool_allowed("read_file"))

    def test_activation_revokes_cloud_consent_and_fails_closed(self):
        with patch.dict(brain.state, {"model_lock": "cloud", "model_lock_layer": "API",
                                      "cloud_sensitive_consent_until": 999999}, clear=False), \
                patch.object(brain.mcp_bridge, "mcp_stop"), \
                patch.object(brain, "start_local_server", return_value=False) as start:
            result = brain.handle_offline_command("on")
            self.assertFalse(result["ok"])
            self.assertTrue(offline_mode.is_enabled())
            self.assertNotIn("cloud_sensitive_consent_until", brain.state)
            self.assertIsNone(brain.controller_route("general"))
            start.assert_called_once_with("qwen3")

    def test_activation_and_explicit_online_transition(self):
        with patch.dict(brain.state, {}, clear=False), patch.object(brain, "API_KEY", "placeholder"), \
                patch.object(brain.mcp_bridge, "mcp_stop"), \
                patch.object(brain.mcp_bridge, "mcp_start") as mcp, \
                patch.object(brain, "start_local_server", return_value=True):
            self.assertTrue(brain.handle_offline_command("on")["ok"])
            self.assertEqual(brain.controller_route("general")["model"], "qwen3")
            self.assertTrue(brain.handle_offline_command("off")["ok"])
            self.assertFalse(offline_mode.is_enabled())
            self.assertEqual(brain.state["model_lock"], "qwen3")
            mcp.assert_called_once()

    def test_online_requires_key_after_keyless_start(self):
        with patch.object(brain, "API_KEY", ""):
            self.assertFalse(brain.handle_offline_command("off")["ok"])
            self.assertTrue(offline_mode.is_enabled())

    def test_offline_main_skips_updater_cloud_warmup_and_mcp_start(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            mock_update = stack.enter_context(patch("brain_auto_update.apply_update_if_safe"))
            mock_mcp = stack.enter_context(patch.object(brain.mcp_bridge, "mcp_start"))
            mock_route = stack.enter_context(patch.object(brain, "controller_route"))
            mock_warm = stack.enter_context(patch.object(brain, "ask_warmup_model"))
            mock_activation = stack.enter_context(patch.object(brain, "handle_offline_command"))
            stack.enter_context(patch("atexit.register"))
            stack.enter_context(patch("signal.signal"))
            stack.enter_context(patch("memory.transactional_restore.recover_interrupted_restore_transactions",
                                      return_value={"ok": True}))
            stack.enter_context(patch.object(brain, "load_memory", return_value={"entries": []}))
            stack.enter_context(patch.object(brain.phase4_proposal_manager, "ToolProposalManager"))
            stack.enter_context(patch.object(brain, "load_stats"))
            stack.enter_context(patch.object(brain.task_manager, "recover_active_tasks", return_value=[]))
            stack.enter_context(patch.object(brain.chat_system, "load_or_create_active_chat", return_value=None))
            stack.enter_context(patch.object(brain, "TOOL_PROPOSAL_MANAGER", None))
            stack.enter_context(patch("builtins.input", side_effect=EOFError))
            brain.main()
            for mock in (mock_update, mock_mcp, mock_route, mock_warm):
                mock.assert_not_called()
            mock_activation.assert_called_once_with("on")


if __name__ == "__main__":
    unittest.main()
