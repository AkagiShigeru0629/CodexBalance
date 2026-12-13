from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from .launcher_binding import LauncherBinding
from .runtime import (
    CodexPackage,
    ProcessInfo,
    RunningCodex,
    activate_codex,
    discover_codex_packages,
    find_running_codex,
    runtime_processes,
    select_codex_package,
)

logger = logging.getLogger(__name__)


class LauncherStartError(RuntimeError):
    pass


class DebugPortTimeoutError(LauncherStartError):
    pass


def _startfile_launcher(
    target: Path,
    arguments: str,
    working_directory: Path,
) -> None:
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise OSError("当前系统不支持 Windows Shell 启动")
    if arguments:
        startfile(
            str(target),
            arguments=arguments,
            cwd=str(working_directory),
        )
    else:
        startfile(str(target), cwd=str(working_directory))


class BoundLauncher:
    def __init__(
        self,
        *,
        package_discoverer: Callable[[], tuple[CodexPackage, ...]] = (
            discover_codex_packages
        ),
        process_source: Callable[[], Iterable[ProcessInfo]] = runtime_processes,
        activator: Callable[[CodexPackage, int], int] = activate_codex,
        shell_launcher: Callable[[Path, str, Path], None] = _startfile_launcher,
        port_allocator: Callable[[], int] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        timeout_seconds: float = 30.0,
        poll_seconds: float = 0.5,
    ) -> None:
        self._package_discoverer = package_discoverer
        self._process_source = process_source
        self._activator = activator
        self._shell_launcher = shell_launcher
        if port_allocator is None:
            from .controller import allocate_loopback_port

            port_allocator = allocate_loopback_port
        self._port_allocator = port_allocator
        self._sleep = sleep
        self._clock = clock
        self._timeout_seconds = max(0.0, float(timeout_seconds))
        self._poll_seconds = max(0.01, float(poll_seconds))

    def launch(self, binding: LauncherBinding) -> RunningCodex:
        packages = self._discover_packages()
        if binding.kind == "official":
            return self._launch_official(packages)
        return self._launch_third_party(binding, packages)

    def _discover_packages(self) -> tuple[CodexPackage, ...]:
        try:
            return tuple(self._package_discoverer())
        except Exception:
            return ()

    def _launch_official(
        self,
        packages: tuple[CodexPackage, ...],
    ) -> RunningCodex:
        package = select_codex_package(packages)
        if package is None:
            raise LauncherStartError("未找到 Microsoft Store 版 Codex")
        port = int(self._port_allocator())
        try:
            self._activator(package, port)
        except Exception as exc:
            raise LauncherStartError(f"无法启动官方 Codex：{exc}") from exc
        return self._wait_for_debug_port(
            packages,
            expected_port=port,
            description="官方 Codex",
        )

    def _launch_third_party(
        self,
        binding: LauncherBinding,
        packages: tuple[CodexPackage, ...],
    ) -> RunningCodex:
        if not binding.launcher_path:
            raise LauncherStartError("第三方启动器路径为空")
        target = Path(binding.launcher_path)
        if not target.is_absolute() or not target.is_file():
            raise LauncherStartError(f"第三方启动器不存在：{target}")

        working_directory = Path(
            binding.working_directory or str(target.parent)
        )
        logger.info("launcher_request kind=launcher target=%s", target)
        try:
            self._shell_launcher(
                target,
                binding.arguments,
                working_directory,
            )
        except Exception as exc:
            logger.exception(
                "shell_launch_failed target=%s error_type=%s",
                target,
                type(exc).__name__,
            )
            raise LauncherStartError(f"无法启动第三方启动器：{exc}") from exc
        logger.info("shell_launch_accepted target=%s", target)
        return self._wait_for_debug_port(
            packages,
            expected_port=None,
            description=str(target),
        )

    def _wait_for_debug_port(
        self,
        packages: tuple[CodexPackage, ...],
        *,
        expected_port: int | None,
        description: str,
    ) -> RunningCodex:
        deadline = self._clock() + self._timeout_seconds
        while True:
            running = find_running_codex(packages, self._process_source)
            if running is not None and running.debug_port is not None:
                if expected_port is None or running.debug_port == expected_port:
                    return running
            now = self._clock()
            if now >= deadline:
                expected = (
                    f"端口 {expected_port}"
                    if expected_port is not None
                    else "本机调试端口"
                )
                raise DebugPortTimeoutError(
                    f"{description} 未在 {self._timeout_seconds:g} 秒内提供{expected}"
                )
            self._sleep(min(self._poll_seconds, deadline - now))
