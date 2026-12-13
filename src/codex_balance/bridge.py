from __future__ import annotations

import hmac
import json
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .balance import BalanceService
from .models import BalanceSnapshot


@dataclass(frozen=True, slots=True)
class BridgeInfo:
    base_url: str
    token: str
    close: Callable[[], None]


def snapshot_payload(snapshot: BalanceSnapshot) -> dict[str, Any]:
    return {
        "active": snapshot.active,
        "raw_provider": snapshot.raw_provider,
        "cached": snapshot.cached,
        "age_seconds": round(snapshot.age_seconds, 1),
        "fetched_at": snapshot.fetched_at,
        "providers": [
            {
                "provider": item.provider,
                "label": item.label,
                "ok": item.ok,
                "total": str(item.total) if item.ok and item.total is not None else None,
                "currency": item.currency,
                "detail": item.detail,
                "error": item.error,
                "cached": item.cached,
                "age_seconds": round(item.age_seconds, 1),
            }
            for item in snapshot.providers
        ],
    }


class BalanceBridge:
    def start(self, service: BalanceService) -> BridgeInfo:
        token = secrets.token_urlsafe(32)

        class Handler(BaseHTTPRequestHandler):
            server_version = "CodexBalance/0.1"

            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_json(
                self, status: int, payload: dict[str, Any], *, extra_headers=None
            ) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("X-Content-Type-Options", "nosniff")
                for name, value in (extra_headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self) -> bool:
                supplied = self.headers.get("X-Balance-Token", "")
                if not supplied:
                    query = parse_qs(urlparse(self.path).query)
                    supplied = query.get("token", [""])[0]
                return bool(supplied) and hmac.compare_digest(
                    supplied.encode("utf-8", errors="replace"),
                    token.encode("ascii"),
                )

            def _require_auth(self) -> bool:
                if self._authorized():
                    return True
                self._send_json(
                    401,
                    {"ok": False, "error": "unauthorized"},
                )
                return False

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header(
                    "Access-Control-Allow-Headers", "Content-Type, X-Balance-Token"
                )
                self.send_header("Access-Control-Max-Age", "600")
                self.end_headers()

            def do_GET(self) -> None:
                if not self._require_auth():
                    return
                path = urlparse(self.path).path
                if path == "/health":
                    self._send_json(200, {"ok": True})
                    return
                if path == "/api/snapshot":
                    self._send_json(200, snapshot_payload(service.snapshot(force=False)))
                    return
                self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:
                if not self._require_auth():
                    return
                path = urlparse(self.path).path
                if path == "/api/refresh":
                    self._send_json(200, snapshot_payload(service.snapshot(force=True)))
                    return
                self._send_json(404, {"ok": False, "error": "not found"})

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(
            target=server.serve_forever,
            name="codex-balance-bridge",
            daemon=True,
        )
        thread.start()
        close_lock = threading.Lock()
        closed = False

        def close() -> None:
            nonlocal closed
            with close_lock:
                if closed:
                    return
                closed = True
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)

        host, port = server.server_address[:2]
        return BridgeInfo(f"http://{host}:{port}", token, close)
