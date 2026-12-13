from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from codex_balance import controller as controller_module
from codex_balance.bridge import BridgeInfo
from codex_balance.cdp import CdpDiscoveryError, CdpPage
from codex_balance.controller import QUIT_BINDING, OverlayController, OverlaySession
from codex_balance.launcher import DebugPortTimeoutError
from codex_balance.launcher_binding import LauncherBinding
from codex_balance.models import BalanceSnapshot, ProviderBalance
from codex_balance.routing import DEFAULT_ROUTE_KEY, ThreadRoute
from codex_balance.runtime import CodexPackage, ProcessInfo, RunningCodex


ASSETS = Path(__file__).parents[1] / "src" / "codex_balance" / "resources"
PACKAGE = CodexPackage(
    app_id="OpenAI.Codex_test!App",
    version="1.0.0",
    install_path=r"C:\Apps\Codex",
)


class StubService:
    def __init__(self):
        self.force_values = []

    def snapshot(self, force=False):
        self.force_values.append(force)
        return BalanceSnapshot(
            active="deepseek",
            raw_provider="custom",
            providers=(
                ProviderBalance(
                    provider="deepseek",
                    label="DeepSeek",
                    ok=True,
                    total=Decimal("12.34"),
                    detail="ok",
                ),
            ),
            fetched_at=100.0,
        )


class StubBridge:
    def __init__(self):
        self.started_with = None
        self.close_count = 0

    def start(self, service):
        self.started_with = service
        return BridgeInfo(
            base_url="http://127.0.0.1:45555",
            token="controller-test-token",
            close=self.close,
        )

    def close(self):
        self.close_count += 1


class StubCdp(QObject):
    connected = Signal()
    disconnected = Signal()
    connection_error = Signal(str)
    evaluation_finished = Signal(int, object)
    binding_called = Signal(str, str)

    instances = []

    def __init__(self):
        super().__init__()
        self.is_connected = False
        self.websocket_url = None
        self.init_scripts = []
        self.bindings = []
        self.expressions = []
        self.close_called = False
        self.closed_by_user = False
        StubCdp.instances.append(self)

    def connect(self, websocket_url):
        self.websocket_url = websocket_url
        self.is_connected = True
        self.connected.emit()

    def add_init_script(self, expression, timeout_ms=5000):
        self.init_scripts.append(expression)
        return 1

    def add_binding(self, name, timeout_ms=5000):
        self.bindings.append(name)
        return 3

    def evaluate(self, expression, timeout_ms=5000):
        self.expressions.append(expression)
        return 2

    def close(self):
        self.close_called = True
        if self.is_connected:
            self.is_connected = False
            self.disconnected.emit()


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _page(port=9222, name="main"):
    return CdpPage(
        target_id=name,
        url="app://-/index.html",
        websocket_url=f"ws://127.0.0.1:{port}/devtools/page/{name}",
    )


def _controller(**overrides):
    StubCdp.instances = []
    bridge = StubBridge()
    pages = [_page()]
    page_calls = []

    def discover_page(port):
        page_calls.append(port)
        return pages.pop(0)

    settings = {
        "service_factory": StubService,
        "bridge_factory": lambda: bridge,
        "package_discoverer": lambda: (PACKAGE,),
        "process_source": lambda: (),
        "page_discoverer": discover_page,
        "cdp_factory": lambda: StubCdp(),
        "activator": lambda package, port: 8888,
        "port_allocator": lambda: 9333,
        "sleep": lambda seconds: None,
        "max_attempts": 3,
        "route_loader": lambda: {},
        "assets_root": ASSETS,
    }
    settings.update(overrides)
    controller = OverlayController(**settings)
    controller._test_bridge = bridge
    controller._test_page_calls = page_calls
    return controller


def test_attaches_to_existing_debug_port():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )
    )

    session = controller.connect_or_launch(lambda message: False)

    assert session == OverlaySession("attached", 9222, "已附着到正在运行的 Codex")
    assert controller._test_bridge.started_with is not None
    assert len(controller._test_page_calls) == 1
    assert StubCdp.instances[0].is_connected is True
    assert StubCdp.instances[0].bindings == ["codexBalanceRefresh", "codexBalanceQuit"]
    assert "codex-balance-overlay-root" in StubCdp.instances[0].expressions[0]
    controller.stop()


def test_launches_when_codex_absent():
    activated = []
    controller = _controller(
        activator=lambda package, port: activated.append((package, port)) or 7777
    )

    session = controller.connect_or_launch(lambda message: False)

    assert session.mode == "launched"
    assert session.port == 9333
    assert activated == [(PACKAGE, 9333)]
    assert StubCdp.instances[0].websocket_url.endswith("/main")
    controller.stop()


def test_does_not_restart_without_confirmation():
    confirmed = []
    stopped = []
    activated = []
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline="Codex.exe",
            ),
        ),
        codex_stopper=lambda running: stopped.append(running),
        activator=lambda package, port: activated.append((package, port)) or 1,
    )

    session = controller.connect_or_launch(
        lambda message: confirmed.append(message) or False
    )

    assert session.mode == "needs_restart"
    assert session.port is None
    assert "未开启本机调试端口" in session.message
    assert len(confirmed) == 1
    assert stopped == []
    assert activated == []
    assert StubCdp.instances == []


def test_connect_bound_starts_launcher_before_starting_overlay():
    calls = []

    class FakeBoundLauncher:
        def launch(self, binding):
            calls.append(("launcher", binding))
            return RunningCodex(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                debug_port=9222,
            )

    def service_factory():
        calls.append(("service",))
        return StubService()

    binding = LauncherBinding(kind="official")
    controller = _controller(
        bound_launcher=FakeBoundLauncher(),
        service_factory=service_factory,
    )

    session = controller.connect_bound(binding)

    assert session.mode == "attached"
    assert calls[:2] == [("launcher", binding), ("service",)]
    controller.stop()


def test_connect_bound_attaches_to_returned_debug_port():
    class FakeBoundLauncher:
        def launch(self, binding):
            return RunningCodex(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                debug_port=9444,
            )

    controller = _controller(bound_launcher=FakeBoundLauncher())

    session = controller.connect_bound(LauncherBinding(kind="official"))

    assert session == OverlaySession(
        "attached",
        9444,
        "已启动所选启动器并附着余额监控",
    )
    assert controller._test_page_calls == [9444]
    controller.stop()


def test_connect_bound_reports_no_debug_port_without_restart_prompt():
    class FakeBoundLauncher:
        def launch(self, binding):
            raise DebugPortTimeoutError("启动器未提供调试端口")

    controller = _controller(bound_launcher=FakeBoundLauncher())

    session = controller.connect_bound(LauncherBinding(kind="official"))

    assert session.mode == "error"
    assert session.port is None
    assert session.message == "启动器未提供调试端口"
    assert StubCdp.instances == []


def test_reattaches_after_page_reload(qtbot):
    pages = [_page(9222, "first"), _page(9222, "second")]
    clients = []

    def next_cdp():
        client = StubCdp()
        clients.append(client)
        return client

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        page_discoverer=lambda port: pages.pop(0),
        cdp_factory=next_cdp,
    )
    assert controller.connect_or_launch(lambda message: False).mode == "attached"

    clients[0].closed_by_user = True
    clients[0].disconnected.emit()

    qtbot.waitUntil(lambda: len(clients) == 2 and clients[1].is_connected, timeout=1500)
    assert clients[1].websocket_url.endswith("/second")
    assert clients[1].expressions[0].find("codex-balance-overlay-root") >= 0
    controller.stop()


def test_retries_with_bounded_attempts():
    page_calls = []
    sleeps = []

    def always_missing(port):
        page_calls.append(port)
        raise CdpDiscoveryError("not ready")

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        page_discoverer=always_missing,
        sleep=lambda seconds: sleeps.append(seconds),
        max_attempts=3,
    )

    session = controller.connect_or_launch(lambda message: False)

    assert session.mode == "error"
    assert len(page_calls) == 3
    assert len(sleeps) == 2
    assert controller._test_bridge.close_count == 1
    assert StubCdp.instances == []


def test_waits_until_delayed_codex_page_is_ready():
    clock = FakeClock()
    page_calls = []

    def delayed_page(port):
        page_calls.append(port)
        if len(page_calls) < 26:
            raise CdpDiscoveryError("页面尚未就绪")
        return _page(port)

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        page_discoverer=delayed_page,
        sleep=clock.sleep,
        clock=clock,
        max_attempts=60,
        attempt_delay=0.5,
        page_ready_timeout_seconds=15.0,
    )

    session = controller.connect_or_launch(lambda message: False)

    assert session.mode == "attached"
    assert len(page_calls) == 26
    assert clock.now == 12.5
    controller.stop()


def test_termination_stops_bridge_after_bounded_reattach(qtbot):
    first_page = True
    clients = []

    def page(port):
        nonlocal first_page
        if first_page:
            first_page = False
            return _page(port)
        raise CdpDiscoveryError("Codex exited")

    def next_cdp():
        client = StubCdp()
        clients.append(client)
        return client

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        page_discoverer=page,
        cdp_factory=next_cdp,
        max_attempts=2,
    )
    controller.connect_or_launch(lambda message: False)

    with qtbot.waitSignal(controller.terminated, timeout=2000) as blocker:
        clients[0].disconnected.emit()

    assert "Codex" in blocker.args[0]
    assert controller.session is not None
    assert controller.session.mode == "error"
    assert controller._test_bridge.close_count == 1


def test_health_reattach_exits_when_codex_process_is_gone(qtbot):
    codex_running = {"value": True}
    page_attempts = {"value": 0}

    def processes():
        if not codex_running["value"]:
            return ()
        return (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )

    def page(port):
        page_attempts["value"] += 1
        if page_attempts["value"] == 1:
            return _page(port)
        raise CdpDiscoveryError("页面已关闭")

    controller = _controller(
        process_source=processes,
        page_discoverer=page,
        max_attempts=2,
    )
    assert controller.connect_or_launch(lambda message: False).mode == "attached"

    codex_running["value"] = False
    with qtbot.waitSignal(controller.terminated, timeout=2000) as blocker:
        controller.reattach(terminal_on_failure=False)

    assert "Codex 已退出" in blocker.args[0]
    assert controller.session is not None
    assert controller.session.mode == "error"
    assert controller._test_bridge.close_count == 1
    assert page_attempts["value"] == 1


def test_stop_removes_overlay_before_closing_cdp():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )
    )
    controller.connect_or_launch(lambda message: False)

    controller.stop()

    expressions = StubCdp.instances[0].expressions
    assert "codex-balance-overlay-root" in expressions[-1]
    assert "remove" in expressions[-1]
    assert StubCdp.instances[0].close_called is True


def test_manual_refresh_binding_queries_and_pushes_snapshot():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )
    )
    controller.connect_or_launch(lambda message: False)

    StubCdp.instances[0].binding_called.emit("codexBalanceRefresh", "manual")

    assert controller._service.force_values == [False, True]
    assert "__codexBalanceApplySnapshot" in StubCdp.instances[0].expressions[-1]
    controller.stop()


def test_auto_refresh_timer_queries_and_pushes_snapshot(qtbot):
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        refresh_interval_ms=25,
    )
    controller.connect_or_launch(lambda message: False)

    qtbot.waitUntil(
        lambda: True in controller._service.force_values,
        timeout=1000,
    )

    assert any(
        "__codexBalanceApplySnapshot" in expression
        for expression in StubCdp.instances[0].expressions
    )
    controller.stop()


def test_initial_payload_contains_thread_routes():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        route_loader=lambda: {
            "thread-1": ThreadRoute(
                provider_key="tencent",
                provider_label="腾讯云",
                model_id="deepseek-flash",
                display_name="DeepSeek V4.1 Flash",
            )
        },
    )
    controller.connect_or_launch(lambda message: False)

    assert '"threadRoutes":{"thread-1":' in StubCdp.instances[0].expressions[0]
    assert '"provider_label":"腾讯云"' in StubCdp.instances[0].expressions[0]
    controller.stop()


def test_route_refresh_pushes_updated_provider_map(qtbot):
    calls = 0

    def route_loader():
        nonlocal calls
        calls += 1
        provider = "DeepSeek" if calls == 1 else "腾讯云"
        key = "deepseek" if calls == 1 else "tencent"
        return {
            "thread-1": ThreadRoute(
                provider_key=key,
                provider_label=provider,
                model_id="deepseek-flash",
                display_name="DeepSeek V4.1 Flash",
            )
        }

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        route_loader=route_loader,
        route_interval_ms=20,
    )
    controller.connect_or_launch(lambda message: False)

    qtbot.waitUntil(
        lambda: any(
            "__codexBalanceApplyRoutes" in expression
            and "腾讯云" in expression
            for expression in StubCdp.instances[0].expressions
        ),
        timeout=1000,
    )
    controller.stop()


def test_health_timeout_reconnects_silently_lost_cdp(qtbot):
    pages = [_page(9222, "first"), _page(9222, "second")]
    clients = []

    def next_cdp():
        client = StubCdp()
        clients.append(client)
        return client

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        page_discoverer=lambda port: pages.pop(0),
        cdp_factory=next_cdp,
        health_interval_ms=20,
        health_timeout_ms=20,
    )
    controller.connect_or_launch(lambda message: False)
    qtbot.waitUntil(lambda: len(clients[0].expressions) >= 2, timeout=1000)

    request_id = controller._health_request_id
    clients[0].evaluation_finished.emit(request_id, {"timeout": True})

    qtbot.waitUntil(
        lambda: len(clients) == 2 and clients[1].is_connected,
        timeout=1500,
    )
    assert clients[1].websocket_url.endswith("/second")
    controller.stop()


def test_stop_releases_bridge_and_cdp():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )
    )
    controller.connect_or_launch(lambda message: False)

    controller.stop()

    assert controller._test_bridge.close_count == 1
    assert StubCdp.instances[0].close_called is True


def test_initial_payload_contains_default_route():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        route_loader=lambda: {},
        default_route_loader=lambda: ThreadRoute(
            provider_key="tencent",
            provider_label="腾讯云",
            model_id="hy4-flash",
            display_name="当前路由",
        ),
    )
    controller.connect_or_launch(lambda message: False)

    expression = StubCdp.instances[0].expressions[0]
    assert f'"{DEFAULT_ROUTE_KEY}"' in expression
    assert '"provider_label":"腾讯云"' in expression
    controller.stop()


def test_route_refresh_pushes_updated_default_route(qtbot):
    calls = 0

    def default_route_loader():
        nonlocal calls
        calls += 1
        return ThreadRoute(
            provider_key="deepseek" if calls == 1 else "tencent",
            provider_label="DeepSeek" if calls == 1 else "腾讯云",
            model_id="hy4-flash",
            display_name="当前路由",
        )

    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        ),
        route_loader=lambda: {},
        default_route_loader=default_route_loader,
        route_interval_ms=20,
    )
    controller.connect_or_launch(lambda message: False)

    qtbot.waitUntil(
        lambda: any(
            "__codexBalanceApplyRoutes" in expression and "腾讯云" in expression
            for expression in StubCdp.instances[0].expressions
        ),
        timeout=1000,
    )
    controller.stop()


def test_health_check_sends_heartbeat():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )
    )
    controller.connect_or_launch(lambda message: False)
    controller._check_cdp_health()

    assert StubCdp.instances[0].expressions[-1] == (
        "if (typeof window.__codexBalanceHeartbeat === 'function') {"
        "window.__codexBalanceHeartbeat();"
        "}"
    )
    controller.stop()


def test_quit_binding_requests_quit():
    controller = _controller(
        process_source=lambda: (
            ProcessInfo(
                pid=321,
                executable=r"C:\Apps\Codex\Codex.exe",
                cmdline=(
                    "Codex.exe --remote-debugging-address=127.0.0.1 "
                    "--remote-debugging-port=9222"
                ),
            ),
        )
    )
    requests = []
    controller.quit_requested.connect(lambda: requests.append(True))
    controller.connect_or_launch(lambda message: False)

    assert QUIT_BINDING in StubCdp.instances[0].bindings
    controller._on_binding_called(QUIT_BINDING, "quit")
    assert requests == [True]
    controller.stop()
