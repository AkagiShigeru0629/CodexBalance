from __future__ import annotations

import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal

from .balance import BalanceService
from .bridge import BalanceBridge, BridgeInfo
from .cdp import CdpClient, CdpError, CdpPage, discover_codex_page
from .launcher import BoundLauncher, LauncherStartError
from .launcher_binding import LauncherBinding
from .payload import (
    build_overlay_expression,
    build_overlay_heartbeat_expression,
    build_overlay_routes_expression,
    build_overlay_update_expression,
)
from .routing import (
    DEFAULT_ROUTE_KEY,
    ThreadRoute,
    load_default_route,
    load_thread_routes,
)
from .runtime import (
    CodexPackage,
    RunningCodex,
    activate_codex,
    discover_codex_packages,
    find_running_codex,
    runtime_processes,
    select_codex_package,
)

OverlayMode = Literal["attached", "launched", "needs_restart", "error"]
REFRESH_BINDING = "codexBalanceRefresh"
QUIT_BINDING = "codexBalanceQuit"
AUTO_REFRESH_MS = 60_000
HEALTH_CHECK_MS = 10_000
HEALTH_TIMEOUT_MS = 2_000
ROUTE_REFRESH_MS = 10_000
PAGE_READY_TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True, slots=True)
class OverlaySession:
    mode: OverlayMode
    port: int | None
    message: str


def allocate_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _terminate_codex(running: RunningCodex) -> None:
    import psutil

    process = psutil.Process(running.pid)
    process.terminate()
    process.wait(timeout=5)


class OverlayController(QObject):
    terminated = Signal(str)
    quit_requested = Signal()

    def __init__(
        self,
        *,
        service_factory: Callable[[], BalanceService] = BalanceService,
        bridge_factory: Callable[[], BalanceBridge] = BalanceBridge,
        package_discoverer: Callable[[], tuple[CodexPackage, ...]] = discover_codex_packages,
        process_source: Callable = runtime_processes,
        page_discoverer: Callable[[int], CdpPage] = discover_codex_page,
        cdp_factory: Callable[[], CdpClient] = CdpClient,
        activator: Callable[[CodexPackage, int], int] = activate_codex,
        bound_launcher: BoundLauncher | None = None,
        codex_stopper: Callable[[RunningCodex], None] = _terminate_codex,
        port_allocator: Callable[[], int] = allocate_loopback_port,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        max_attempts: int = 60,
        attempt_delay: float = 0.35,
        page_ready_timeout_seconds: float = PAGE_READY_TIMEOUT_SECONDS,
        refresh_interval_ms: int = AUTO_REFRESH_MS,
        health_interval_ms: int = HEALTH_CHECK_MS,
        health_timeout_ms: int = HEALTH_TIMEOUT_MS,
        route_loader: Callable[[], dict[str, ThreadRoute]] = load_thread_routes,
        default_route_loader: Callable[[], ThreadRoute | None] = load_default_route,
        route_interval_ms: int = ROUTE_REFRESH_MS,
        assets_root: Path | None = None,
    ) -> None:
        super().__init__()
        self._service_factory = service_factory
        self._bridge_factory = bridge_factory
        self._package_discoverer = package_discoverer
        self._process_source = process_source
        self._page_discoverer = page_discoverer
        self._cdp_factory = cdp_factory
        self._activator = activator
        self._bound_launcher = bound_launcher or BoundLauncher(
            package_discoverer=package_discoverer,
            process_source=process_source,
            activator=activator,
            port_allocator=port_allocator,
            sleep=sleep,
        )
        self._codex_stopper = codex_stopper
        self._port_allocator = port_allocator
        self._sleep = sleep
        self._clock = clock
        self._max_attempts = max(1, int(max_attempts))
        self._attempt_delay = max(0.0, float(attempt_delay))
        self._page_ready_timeout_seconds = max(
            0.0,
            float(page_ready_timeout_seconds),
        )
        self._refresh_interval_ms = max(1, int(refresh_interval_ms))
        self._health_interval_ms = max(1, int(health_interval_ms))
        self._health_timeout_ms = max(1, int(health_timeout_ms))
        self._route_loader = route_loader
        self._default_route_loader = default_route_loader
        self._route_interval_ms = max(1, int(route_interval_ms))
        self._routes: dict[str, dict[str, object]] = {}
        self._assets_root = assets_root or Path(__file__).with_name("resources")

        self._service = None
        self._bridge = None
        self._bridge_info: BridgeInfo | None = None
        self._cdp = None
        self._session: OverlaySession | None = None
        self._stopping = False
        self._reattach_scheduled = False
        self._health_request_id: int | None = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(False)
        self._refresh_timer.setInterval(self._refresh_interval_ms)
        self._refresh_timer.timeout.connect(self._refresh_balance)
        self._health_timer = QTimer(self)
        self._health_timer.setSingleShot(False)
        self._health_timer.setInterval(self._health_interval_ms)
        self._health_timer.timeout.connect(self._check_cdp_health)
        self._route_timer = QTimer(self)
        self._route_timer.setSingleShot(False)
        self._route_timer.setInterval(self._route_interval_ms)
        self._route_timer.timeout.connect(self._refresh_routes)

    @property
    def session(self) -> OverlaySession | None:
        return self._session

    def status_text(self) -> str:
        return self._session.message if self._session else "尚未连接 Codex"

    def _set_session(self, mode: OverlayMode, port: int | None, message: str):
        self._session = OverlaySession(mode, port, message)
        return self._session

    def _discover_page(self, port: int) -> CdpPage:
        last_error: Exception | None = None
        deadline = self._clock() + self._page_ready_timeout_seconds
        for attempt in range(self._max_attempts):
            try:
                return self._page_discoverer(port)
            except (CdpError, OSError) as exc:
                last_error = exc
            if attempt + 1 >= self._max_attempts:
                break
            remaining = deadline - self._clock()
            if remaining <= 0:
                break
            self._sleep(min(self._attempt_delay, remaining))
        raise CdpError(str(last_error or "Codex 调试页面尚未就绪"))

    def _wait_for_connection(self, cdp) -> None:
        if getattr(cdp, "is_connected", False):
            return
        loop = QEventLoop()
        cdp.connected.connect(loop.quit)
        QTimer.singleShot(3000, loop.quit)
        loop.exec()
        if not getattr(cdp, "is_connected", False):
            raise CdpError("连接 Codex 调试页面超时")

    def _connect_cdp(self, port: int, *, action_message: str) -> None:
        page = self._discover_page(port)
        cdp = self._cdp_factory()
        cdp.connected.connect(self._on_connected)
        cdp.disconnected.connect(self._on_disconnected)
        cdp.connection_error.connect(self._on_connection_error)
        cdp.binding_called.connect(self._on_binding_called)
        cdp.evaluation_finished.connect(self._on_evaluation_finished)
        cdp.connect(page.websocket_url)
        self._wait_for_connection(cdp)
        cdp.add_binding(REFRESH_BINDING)
        cdp.add_binding(QUIT_BINDING)
        self._routes = self._load_routes()
        snapshot = self._service.snapshot(force=False)
        refresh_expression = build_overlay_expression(
            self._assets_root,
            self._bridge_info,
            snapshot,
            clear_disabled=False,
            thread_routes=self._routes,
        )
        manual_expression = build_overlay_expression(
            self._assets_root,
            self._bridge_info,
            snapshot,
            clear_disabled=True,
            thread_routes=self._routes,
        )
        cdp.add_init_script(refresh_expression)
        cdp.evaluate(manual_expression)
        self._cdp = cdp
        self._health_request_id = None
        self._health_timer.start()
        self._refresh_timer.start()
        self._route_timer.start()
        self._set_session(
            self._session.mode if self._session else "attached",
            port,
            action_message,
        )

    def _start_on_port(self, port: int, mode: OverlayMode, message: str):
        self._service = self._service_factory()
        self._bridge = self._bridge_factory()
        self._bridge_info = self._bridge.start(self._service)
        self._set_session(mode, port, message)
        try:
            self._connect_cdp(port, action_message=message)
        except Exception as exc:
            self.stop()
            return self._set_session("error", port, f"无法注入余额浮层：{exc}")
        return self._session

    def connect_or_launch(
        self,
        confirm_restart: Callable[[str], bool],
    ) -> OverlaySession:
        self.stop()
        self._stopping = False
        try:
            packages = tuple(self._package_discoverer())
            package = select_codex_package(packages)
            if package is None:
                return self._set_session("error", None, "未找到 Microsoft Store 版 Codex")

            running = find_running_codex(packages, self._process_source)
            if running is not None and running.debug_port is not None:
                return self._start_on_port(
                    running.debug_port,
                    "attached",
                    "已附着到正在运行的 Codex",
                )

            if running is not None:
                prompt = (
                    "Codex 正在运行但未开启本机调试端口。"
                    "是否结束当前 Codex，并由 Codex Balance 重新启动？"
                )
                if not confirm_restart(prompt):
                    return self._set_session(
                        "needs_restart",
                        None,
                        "Codex 未开启本机调试端口；未结束或重启 Codex。",
                    )
                self._codex_stopper(running)

            port = int(self._port_allocator())
            self._activator(package, port)
            return self._start_on_port(
                port,
                "launched",
                "已启动 Codex 并注入余额浮层",
            )
        except Exception as exc:
            return self._set_session("error", None, f"连接 Codex 失败：{exc}")

    def connect_bound(self, binding: LauncherBinding) -> OverlaySession:
        self.stop()
        self._stopping = False
        try:
            running = self._bound_launcher.launch(binding)
            if running.debug_port is None:
                raise LauncherStartError("所选启动器未提供本机调试端口")
            return self._start_on_port(
                running.debug_port,
                "attached",
                "已启动所选启动器并附着余额监控",
            )
        except LauncherStartError as exc:
            return self._set_session("error", None, str(exc))
        except Exception as exc:
            return self._set_session(
                "error",
                None,
                f"连接所选启动器失败：{exc}",
            )

    def _on_connected(self) -> None:
        return

    def _on_connection_error(self, message: str) -> None:
        if not self._stopping:
            self._set_session("error", self._session.port if self._session else None, message)

    def _on_binding_called(self, name: str, payload: str) -> None:
        if name == REFRESH_BINDING and payload == "manual":
            self._refresh_balance()
        elif name == QUIT_BINDING and payload == "quit":
            self.quit_requested.emit()

    def _load_routes(self) -> dict[str, dict[str, object]]:
        try:
            routes = self._route_loader()
        except Exception:
            return self._routes
        payload = {
            str(thread_id): route.payload()
            for thread_id, route in routes.items()
        }
        try:
            default_route = self._default_route_loader()
        except Exception:
            default_route = None
        if default_route is not None:
            payload[DEFAULT_ROUTE_KEY] = default_route.payload()
        return payload

    def _refresh_routes(self) -> None:
        if self._stopping or self._cdp is None:
            return
        routes = self._load_routes()
        if routes == self._routes:
            return
        self._routes = routes
        self._cdp.evaluate(build_overlay_routes_expression(routes))

    def _on_evaluation_finished(self, request_id: int, result: object) -> None:
        if request_id != self._health_request_id:
            return
        self._health_request_id = None
        failed = isinstance(result, dict) and (
            bool(result.get("timeout")) or bool(result.get("error"))
        )
        if failed:
            self._schedule_health_reattach()

    def _check_cdp_health(self) -> None:
        if self._stopping or self._health_request_id is not None:
            return
        if self._cdp is None or not getattr(self._cdp, "is_connected", False):
            self._schedule_health_reattach()
            return
        self._health_request_id = self._cdp.evaluate(
            build_overlay_heartbeat_expression(),
            timeout_ms=self._health_timeout_ms,
        )

    def _schedule_health_reattach(self) -> None:
        if self._stopping or self._reattach_scheduled:
            return
        self._reattach_scheduled = True
        QTimer.singleShot(
            0,
            lambda: self.reattach(terminal_on_failure=False),
        )

    def _refresh_balance(self) -> None:
        if self._stopping or self._service is None or self._cdp is None:
            return
        snapshot = self._service.snapshot(force=True)
        self._cdp.evaluate(build_overlay_update_expression(snapshot))

    def _on_disconnected(self) -> None:
        if self._stopping or self._reattach_scheduled:
            return
        self._reattach_scheduled = True
        QTimer.singleShot(0, self.reattach)

    def _codex_process_is_running(self) -> bool:
        try:
            packages = tuple(self._package_discoverer())
            return (
                find_running_codex(packages, self._process_source)
                is not None
            )
        except Exception:
            return True

    def reattach(self, *, terminal_on_failure: bool = True) -> bool:
        self._reattach_scheduled = False
        self._health_request_id = None
        self._health_timer.stop()
        if self._stopping or self._session is None or self._session.port is None:
            return False
        port = self._session.port
        if not self._codex_process_is_running():
            message = "Codex 已退出"
            self.stop()
            self._set_session("error", port, message)
            self.terminated.emit(message)
            return False
        mode = self._session.mode if self._session.mode in {"attached", "launched"} else "attached"
        old_cdp = self._cdp
        self._cdp = None
        if old_cdp is not None:
            old_cdp.blockSignals(True)
            try:
                old_cdp.close()
            finally:
                old_cdp.blockSignals(False)
        try:
            self._connect_cdp(port, action_message="已重新附着到 Codex")
            self._session = OverlaySession(mode, port, "已重新附着到 Codex")
            return True
        except Exception as exc:
            message = f"Codex 已退出或调试页面不可用：{exc}"
            if not terminal_on_failure and self._codex_process_is_running():
                self._set_session("error", port, message)
                self._health_timer.start()
                return False
            self.stop()
            self._set_session("error", port, message)
            self.terminated.emit(message)
            return False

    def stop(self) -> None:
        self._stopping = True
        self._reattach_scheduled = False
        self._health_request_id = None
        self._health_timer.stop()
        self._route_timer.stop()
        self._refresh_timer.stop()
        if self._cdp is not None:
            cdp, self._cdp = self._cdp, None
            try:
                cdp.evaluate(
                    "if (window.__codexBalanceOverlayCleanup) {"
                    "window.__codexBalanceOverlayCleanup();"
                    "} const root = document.getElementById("
                    "'codex-balance-overlay-root'); if (root) root.remove();",
                    timeout_ms=500,
                )
            except Exception:
                pass
            cdp.blockSignals(True)
            try:
                cdp.close()
            finally:
                cdp.blockSignals(False)
        if self._bridge_info is not None:
            bridge_info, self._bridge_info = self._bridge_info, None
            bridge_info.close()
        self._bridge = None
        self._service = None
