"""Token-protected, read-only loopback dashboard for mobile browsers."""
from __future__ import annotations

import hmac
import json
import secrets
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


_ALLOWED_FIELDS = frozenset({
    "brain", "model", "provider", "requests", "successes", "failures",
    "free_models", "memory_total", "memory_categories", "task_total",
    "task_statuses", "task_priorities", "tools_total", "tools_enabled",
    "local_processes", "mcp_alive", "candidate_count",
})

_HTML = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>Personal AI Brain</title>
<style>
:root{color-scheme:dark;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#10141c;color:#edf2fa}
*{box-sizing:border-box}body{margin:0;padding:env(safe-area-inset-top) 14px env(safe-area-inset-bottom);background:linear-gradient(160deg,#182235,#10141c 48%);min-height:100vh}
main{max-width:760px;margin:0 auto;padding:18px 0 32px}
header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px}
h1{font-size:20px;line-height:1.2;margin:0} .sub{font-size:12px;color:#a9b8cc;margin-top:5px}
button{border:1px solid #42536c;border-radius:12px;background:#24344b;color:#fff;padding:11px 14px;font-size:14px;font-weight:600;min-height:44px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.card{background:#1a2433;border:1px solid #2b3a50;border-radius:16px;padding:14px;min-width:0}
.card.wide{grid-column:1/-1}.k{font-size:11px;color:#a9b8cc;text-transform:uppercase;letter-spacing:.06em}
.v{font-size:21px;font-weight:700;margin-top:7px;overflow-wrap:anywhere}.small{font-size:13px;color:#b8c5d6;margin-top:6px;line-height:1.5}
.ok{color:#78d6a4}.warn{color:#f0c77b}.bad{color:#ff9292}
.row{display:flex;justify-content:space-between;gap:10px;padding:5px 0;border-bottom:1px solid #2b3a50;font-size:13px}
.row:last-child{border:0}.foot{font-size:11px;color:#8292a8;text-align:center;margin-top:16px}
#status{font-size:12px;color:#a9b8cc}.pill{display:inline-block;padding:4px 8px;border-radius:99px;background:#263b35;color:#8ee0b0;font-size:11px}
@media(min-width:560px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}h1{font-size:23px}}
</style>
</head>
<body>
<main>
<header>
 <div><h1>Personal AI Brain</h1><div class="sub">Локальная панель · только просмотр</div></div>
 <button id="refresh" type="button">Обновить</button>
</header>
<div class="grid">
 <section class="card"><div class="k">Система</div><div id="brain" class="v">—</div><div id="mcp" class="small">MCP: —</div></section>
 <section class="card"><div class="k">Модель</div><div id="model" class="v">—</div><div id="provider" class="small">—</div></section>
 <section class="card"><div class="k">Запросы</div><div id="requests" class="v">—</div><div id="failures" class="small">—</div></section>
 <section class="card"><div class="k">Память</div><div id="memory" class="v">—</div><div id="categories" class="small">—</div></section>
 <section class="card"><div class="k">Задачи</div><div id="tasks" class="v">—</div><div id="task-statuses" class="small">—</div></section>
 <section class="card"><div class="k">Инструменты</div><div id="tools" class="v">—</div><div id="candidates" class="small">—</div></section>
 <section class="card wide"><div class="k">Локальные процессы</div><div id="processes" class="small">—</div></section>
</div>
<div class="foot"><span id="status">Подключение…</span><br>Сервер доступен только на этом устройстве (127.0.0.1)</div>
</main>
<script>
(() => {
 const token = new URLSearchParams(location.search).get("token") || "";
 history.replaceState(null, "", location.pathname);
 const byId = id => document.getElementById(id);
 const set = (id, value) => { byId(id).textContent = value == null ? "—" : String(value); };
 const pairs = obj => Object.entries(obj || {}).map(([k,v]) => k + ": " + v).join(" · ") || "нет данных";
 async function refresh() {
   try {
     const response = await fetch("/api/status?token=" + encodeURIComponent(token), {cache:"no-store"});
     if (!response.ok) throw new Error("HTTP " + response.status);
     const d = await response.json();
     set("brain", d.brain);
     set("model", d.model);
     set("provider", d.provider);
     set("requests", String(d.successes || 0) + " / " + String(d.requests || 0) + " успешно");
     set("failures", "Ошибок: " + String(d.failures || 0) + " · free-моделей: " + String(d.free_models || 0));
     set("memory", String(d.memory_total || 0) + " записей");
     set("categories", pairs(d.memory_categories));
     set("tasks", String(d.task_total || 0));
     set("task-statuses", pairs(d.task_statuses));
     set("tools", String(d.tools_enabled || 0) + " / " + String(d.tools_total || 0));
     set("candidates", "Кандидаты памяти: " + (d.candidate_count == null ? "н/д" : d.candidate_count));
     set("processes", (d.local_processes || []).join(" · ") || "нет активных локальных процессов");
     set("mcp", d.mcp_alive ? "MCP filesystem: работает" : "MCP filesystem: остановлен");
     set("status", "Обновлено " + new Date().toLocaleTimeString());
   } catch (_) {
     set("status", "Нет связи с локальным Brain");
   }
 }
 byId("refresh").addEventListener("click", refresh);
 refresh();
 setInterval(refresh, 15000);
})();
</script>
</body>
</html>
"""


@dataclass
class MobileDashboardHandle:
    url: str
    token: str = field(repr=False)
    server: ThreadingHTTPServer = field(repr=False)
    thread: threading.Thread = field(repr=False)
    _stopped: bool = field(default=False, init=False, repr=False)

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.server.shutdown()
        self.server.server_close()
        if self.thread.is_alive():
            self.thread.join(timeout=2)


class _DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def start_mobile_dashboard(snapshot_provider, *, host: str = "127.0.0.1", port: int = 0) -> MobileDashboardHandle:
    """Start a token-protected, read-only dashboard bound strictly to loopback."""
    if host != "127.0.0.1":
        raise ValueError("DASHBOARD_LOOPBACK_ONLY")
    if not callable(snapshot_provider):
        raise ValueError("DASHBOARD_SNAPSHOT_PROVIDER_REQUIRED")

    auth_token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        server_version = "PersonalAIBrain"
        sys_version = ""

        def log_message(self, format, *args):
            # Never write request paths because they may contain the bearer token.
            return

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; connect-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self, parsed) -> bool:
            expected_port = self.server.server_address[1]
            expected_hosts = {f"127.0.0.1:{expected_port}", f"localhost:{expected_port}"}
            if self.headers.get("Host") not in expected_hosts:
                return False
            query_token = parse_qs(parsed.query).get("token", [""])[0]
            header = self.headers.get("Authorization", "")
            bearer = header[7:] if header.startswith("Bearer ") else ""
            supplied = query_token or bearer
            return bool(supplied) and hmac.compare_digest(supplied, self.server.auth_token)

        def do_GET(self):
            parsed = urlsplit(self.path)
            if not self._authorized(parsed):
                self._send(403, b"Forbidden", "text/plain; charset=utf-8")
                return
            if parsed.path == "/":
                self._send(200, _HTML.encode("utf-8"), "text/html; charset=utf-8")
                return
            if parsed.path != "/api/status":
                self._send(404, b"Not found", "text/plain; charset=utf-8")
                return
            try:
                snapshot = self.server.snapshot_provider()
                if not isinstance(snapshot, dict):
                    raise TypeError("INVALID_DASHBOARD_SNAPSHOT")
                payload = {key: snapshot[key] for key in _ALLOWED_FIELDS if key in snapshot}
                body = json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                self._send(200, body, "application/json; charset=utf-8")
            except Exception:
                self._send(500, b'{"error":"DASHBOARD_SNAPSHOT_UNAVAILABLE"}', "application/json; charset=utf-8")

        def do_POST(self):
            self._send(405, b"Method not allowed", "text/plain; charset=utf-8")

        def do_OPTIONS(self):
            self._send(405, b"Method not allowed", "text/plain; charset=utf-8")

    server = _DashboardServer((host, port), Handler)
    server.auth_token = auth_token
    server.snapshot_provider = snapshot_provider
    thread = threading.Thread(
        target=server.serve_forever,
        name="personal-ai-brain-mobile-dashboard",
        daemon=True,
    )
    thread.start()
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?token={auth_token}"
    return MobileDashboardHandle(url, auth_token, server, thread)
