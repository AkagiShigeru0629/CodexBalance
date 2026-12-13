from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtWebSockets import QWebSocket


class CdpError(RuntimeError):
    pass


class CdpSecurityError(CdpError):
    pass


class CdpDiscoveryError(CdpError):
    pass


@dataclass(frozen=True, slots=True)
class CdpPage:
    target_id: str
    url: str
    websocket_url: str


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CdpDiscoveryError("CDP 地址不允许重定向")


def _fetch_json_list(url: str) -> bytes:
    opener = build_opener(ProxyHandler({}), _RejectRedirects())
    try:
        with opener.open(url, timeout=3.0) as response:
            return response.read()
    except CdpDiscoveryError:
        raise
    except Exception as exc:
        raise CdpDiscoveryError(f"无法读取 CDP 页面列表：{exc}") from exc


def validate_loopback_websocket(
    websocket_url: str, expected_port: int | None = None
) -> None:
    try:
        parsed = urlsplit(websocket_url)
        port = parsed.port
    except ValueError as exc:
        raise CdpSecurityError("CDP WebSocket 地址格式错误") from exc
    if (
        parsed.scheme != "ws"
        or parsed.hostname != "127.0.0.1"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or port is None
        or not 1 <= port <= 65535
        or not re.fullmatch(r"/devtools/page/[^/]+", parsed.path)
    ):
        raise CdpSecurityError("CDP WebSocket 必须使用 127.0.0.1 回环地址")
    if expected_port is not None and port != expected_port:
        raise CdpSecurityError("CDP WebSocket 端口与调试端口不一致")


def discover_codex_page(
    port: int,
    fetcher: Callable[[str], bytes] = _fetch_json_list,
) -> CdpPage:
    if not 1 <= int(port) <= 65535:
        raise CdpDiscoveryError("CDP 端口无效")
    url = f"http://127.0.0.1:{int(port)}/json/list"
    try:
        payload = json.loads(fetcher(url).decode("utf-8"))
    except CdpDiscoveryError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CdpDiscoveryError("CDP 页面列表不是有效 JSON") from exc
    if not isinstance(payload, list):
        raise CdpDiscoveryError("CDP 页面列表格式错误")

    matches: list[CdpPage] = []
    for target in payload:
        if not isinstance(target, dict):
            continue
        if target.get("type") != "page" or target.get("url") != "app://-/index.html":
            continue
        websocket_url = target.get("webSocketDebuggerUrl")
        target_id = target.get("id")
        if not isinstance(websocket_url, str) or not isinstance(target_id, str):
            continue
        try:
            validate_loopback_websocket(websocket_url, expected_port=int(port))
        except CdpSecurityError:
            continue
        matches.append(
            CdpPage(
                target_id=target_id,
                url=target["url"],
                websocket_url=websocket_url,
            )
        )

    if not matches:
        raise CdpDiscoveryError("未找到唯一的 Codex 主页面")
    if len(matches) > 1:
        raise CdpDiscoveryError("检测到多个 Codex 主页面，已拒绝注入")
    return matches[0]


class CdpClient(QObject):
    connected = Signal()
    disconnected = Signal()
    connection_error = Signal(str)
    evaluation_finished = Signal(int, object)
    binding_called = Signal(str, str)

    def __init__(self, *, socket_factory=None) -> None:
        super().__init__()
        self._socket_factory = socket_factory or QWebSocket
        self._socket = None
        self._next_id = 1
        self._pending: dict[int, QTimer] = {}
        self._is_connected = False

    @property
    def is_connected(self) -> bool:
        return self._is_connected

    def connect(self, websocket_url: str) -> None:
        validate_loopback_websocket(websocket_url)
        self.close()
        socket = self._socket_factory()
        self._socket = socket
        socket.connected.connect(self._on_connected)
        socket.disconnected.connect(self._on_disconnected)
        socket.textMessageReceived.connect(self._on_message)
        socket.errorOccurred.connect(
            lambda error: self.connection_error.emit(f"CDP 连接错误：{error}")
        )
        socket.open(QUrl(websocket_url))

    def close(self) -> None:
        for timer in self._pending.values():
            timer.stop()
        self._pending.clear()
        if self._socket is not None:
            socket, self._socket = self._socket, None
            self._is_connected = False
            socket.close()

    def _on_connected(self) -> None:
        self._is_connected = True
        self.connected.emit()

    def _on_disconnected(self) -> None:
        self._is_connected = False
        self.disconnected.emit()

    def _send(self, method: str, params: dict, timeout_ms: int) -> int:
        if self._socket is None:
            raise CdpError("CDP 尚未连接")
        request_id = self._next_id
        self._next_id += 1
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._on_timeout(request_id))
        timer.start(max(100, int(timeout_ms)))
        self._pending[request_id] = timer
        message = {"id": request_id, "method": method, "params": params}
        self._socket.sendTextMessage(
            json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        )
        return request_id

    def _on_timeout(self, request_id: int) -> None:
        timer = self._pending.pop(request_id, None)
        if timer is not None:
            timer.deleteLater()
        self.evaluation_finished.emit(
            request_id, {"error": "CDP 请求超时", "timeout": True}
        )

    def _on_message(self, message: str) -> None:
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            return
        if payload.get("method") == "Runtime.bindingCalled":
            params = payload.get("params")
            if isinstance(params, dict):
                name = params.get("name")
                binding_payload = params.get("payload", "")
                if isinstance(name, str) and isinstance(binding_payload, str):
                    self.binding_called.emit(name, binding_payload)
            return
        request_id = payload.get("id")
        if not isinstance(request_id, int) or request_id not in self._pending:
            return
        timer = self._pending.pop(request_id)
        timer.stop()
        timer.deleteLater()
        if "error" in payload:
            result = {"error": payload["error"]}
        else:
            result = payload.get("result", {})
        self.evaluation_finished.emit(request_id, result)

    def evaluate(self, expression: str, timeout_ms: int = 5000) -> int:
        return self._send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
            timeout_ms,
        )

    def add_init_script(self, expression: str, timeout_ms: int = 5000) -> int:
        return self._send(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": expression},
            timeout_ms,
        )

    def add_binding(self, name: str, timeout_ms: int = 5000) -> int:
        if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name):
            raise ValueError("CDP binding 名称无效")
        return self._send("Runtime.addBinding", {"name": name}, timeout_ms)
