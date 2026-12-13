import json

import pytest
from PySide6.QtCore import QObject, Signal

from codex_balance.cdp import (
    CdpClient,
    CdpDiscoveryError,
    CdpSecurityError,
    discover_codex_page,
    validate_loopback_websocket,
)


def _page(target_id="main", url="app://-/index.html", port=9222):
    return {
        "id": target_id,
        "type": "page",
        "url": url,
        "webSocketDebuggerUrl": (
            f"ws://127.0.0.1:{port}/devtools/page/{target_id}"
        ),
    }


class FakeSocket(QObject):
    connected = Signal()
    disconnected = Signal()
    textMessageReceived = Signal(str)
    errorOccurred = Signal(object)

    def __init__(self):
        super().__init__()
        self.sent = []
        self.opened_url = None

    def open(self, url):
        self.opened_url = url.toString()
        self.connected.emit()

    def sendTextMessage(self, message):
        self.sent.append(json.loads(message))

    def close(self):
        self.disconnected.emit()

    def emit_result(self, request_id, result):
        self.textMessageReceived.emit(
            json.dumps({"id": request_id, "result": result})
        )

    def emit_event(self, method, params):
        self.textMessageReceived.emit(
            json.dumps({"method": method, "params": params})
        )


def test_accepts_only_loopback_websocket():
    validate_loopback_websocket("ws://127.0.0.1:9222/devtools/page/main")
    with pytest.raises(CdpSecurityError):
        validate_loopback_websocket("ws://192.168.1.8:9222/devtools/page/main")
    with pytest.raises(CdpSecurityError):
        validate_loopback_websocket("wss://127.0.0.1:9222/devtools/page/main")


def test_selects_main_codex_page():
    requested = []
    payload = [
        _page("menu", "app://-/menus/main.html"),
        _page("main"),
    ]

    page = discover_codex_page(
        9222,
        lambda url: requested.append(url)
        or json.dumps(payload).encode("utf-8"),
    )

    assert page.target_id == "main"
    assert page.url == "app://-/index.html"
    assert requested == ["http://127.0.0.1:9222/json/list"]


def test_rejects_ambiguous_codex_pages():
    payload = [_page("main"), _page("second")]
    with pytest.raises(CdpDiscoveryError, match="多个"):
        discover_codex_page(9222, lambda url: json.dumps(payload).encode("utf-8"))


def test_rejects_auxiliary_page():
    payload = [_page("menu", "app://-/menus/main.html")]
    with pytest.raises(CdpDiscoveryError, match="主页面"):
        discover_codex_page(9222, lambda url: json.dumps(payload).encode("utf-8"))


def test_evaluate_returns_by_value(qtbot):
    fake = FakeSocket()
    client = CdpClient(socket_factory=lambda: fake)
    client.connect("ws://127.0.0.1:9222/devtools/page/main")

    with qtbot.waitSignal(client.evaluation_finished, timeout=1000) as blocker:
        request_id = client.evaluate("1 + 1")
        fake.emit_result(request_id, {"result": {"type": "number", "value": 2}})

    assert blocker.args == [
        request_id,
        {"result": {"type": "number", "value": 2}},
    ]
    assert fake.sent[0]["method"] == "Runtime.evaluate"
    assert fake.sent[0]["params"] == {
        "expression": "1 + 1",
        "returnByValue": True,
        "awaitPromise": True,
    }


def test_init_script_is_registered(qtbot):
    fake = FakeSocket()
    client = CdpClient(socket_factory=lambda: fake)
    client.connect("ws://127.0.0.1:9222/devtools/page/main")

    with qtbot.waitSignal(client.evaluation_finished, timeout=1000) as blocker:
        request_id = client.add_init_script("window.ready = true")
        fake.emit_result(request_id, {"identifier": "1"})

    assert blocker.args[0] == request_id
    assert fake.sent[0] == {
        "id": request_id,
        "method": "Page.addScriptToEvaluateOnNewDocument",
        "params": {"source": "window.ready = true"},
    }


def test_binding_command_is_registered(qtbot):
    fake = FakeSocket()
    client = CdpClient(socket_factory=lambda: fake)
    client.connect("ws://127.0.0.1:9222/devtools/page/main")

    with qtbot.waitSignal(client.evaluation_finished, timeout=1000) as blocker:
        request_id = client.add_binding("codexBalanceRefresh")
        fake.emit_result(request_id, {})

    assert blocker.args[0] == request_id
    assert fake.sent[0] == {
        "id": request_id,
        "method": "Runtime.addBinding",
        "params": {"name": "codexBalanceRefresh"},
    }


def test_binding_event_is_emitted(qtbot):
    fake = FakeSocket()
    client = CdpClient(socket_factory=lambda: fake)
    client.connect("ws://127.0.0.1:9222/devtools/page/main")

    with qtbot.waitSignal(client.binding_called, timeout=1000) as blocker:
        fake.emit_event(
            "Runtime.bindingCalled",
            {"name": "codexBalanceRefresh", "payload": "manual"},
        )

    assert blocker.args == ["codexBalanceRefresh", "manual"]
