from pathlib import Path

import pytest

from codex_balance.launcher import (
    BoundLauncher,
    DebugPortTimeoutError,
    LauncherStartError,
)
from codex_balance.launcher_binding import LauncherBinding
from codex_balance.runtime import CodexPackage, ProcessInfo


PACKAGE = CodexPackage(
    app_id="OpenAI.Codex_test!App",
    version="1.0.0",
    install_path=r"C:\Apps\Codex",
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _running(port: int = 9222) -> ProcessInfo:
    return ProcessInfo(
        pid=321,
        executable=r"C:\Apps\Codex\Codex.exe",
        cmdline=(
            "Codex.exe --remote-debugging-address=127.0.0.1 "
            f"--remote-debugging-port={port}"
        ),
    )


def test_official_binding_activates_codex_with_allocated_loopback_port():
    calls = []

    def activator(package, port):
        calls.append(("activate", package, port))
        return 123

    def process_source():
        calls.append(("process",))
        return (_running(9222),)

    launcher = BoundLauncher(
        package_discoverer=lambda: (PACKAGE,),
        process_source=process_source,
        activator=activator,
        port_allocator=lambda: 9222,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )

    running = launcher.launch(LauncherBinding(kind="official"))

    assert running.debug_port == 9222
    assert calls[:2] == [
        ("activate", PACKAGE, 9222),
        ("process",),
    ]


def test_third_party_binding_uses_saved_target_arguments_and_working_directory(
    tmp_path,
):
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    executable = launcher_dir / "Glory Codex.exe"
    executable.write_bytes(b"exe")
    shell_calls = []

    def shell_launcher(target, arguments, working_directory):
        shell_calls.append((target, arguments, working_directory))

    bound = BoundLauncher(
        package_discoverer=lambda: (PACKAGE,),
        process_source=lambda: (_running(),),
        shell_launcher=shell_launcher,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )
    binding = LauncherBinding(
        kind="launcher",
        launcher_path=str(executable),
        arguments="--profile 荣耀",
        working_directory=str(launcher_dir),
    )

    running = bound.launch(binding)

    assert running.debug_port == 9222
    assert shell_calls == [
        (executable, "--profile 荣耀", launcher_dir)
    ]


def test_waits_for_new_debug_port_when_launcher_exits(tmp_path):
    executable = tmp_path / "GloryCodexBoot.exe"
    executable.write_bytes(b"exe")
    responses = iter([(), (_running(9333),)])
    clock = FakeClock()
    bound = BoundLauncher(
        package_discoverer=lambda: (PACKAGE,),
        process_source=lambda: next(responses),
        shell_launcher=lambda target, arguments, working_directory: None,
        sleep=clock.sleep,
        clock=clock,
        timeout_seconds=1.0,
        poll_seconds=0.25,
    )

    running = bound.launch(
        LauncherBinding(
            kind="launcher",
            launcher_path=str(executable),
        )
    )

    assert running.debug_port == 9333


def test_times_out_without_debug_port(tmp_path):
    executable = tmp_path / "GloryCodexBoot.exe"
    executable.write_bytes(b"exe")
    clock = FakeClock()
    bound = BoundLauncher(
        package_discoverer=lambda: (PACKAGE,),
        process_source=lambda: (),
        shell_launcher=lambda target, arguments, working_directory: None,
        sleep=clock.sleep,
        clock=clock,
        timeout_seconds=1.0,
        poll_seconds=0.25,
    )

    with pytest.raises(DebugPortTimeoutError):
        bound.launch(
            LauncherBinding(
                kind="launcher",
                launcher_path=str(executable),
            )
        )


def test_returns_existing_debug_codex_after_launcher_starts(tmp_path):
    executable = tmp_path / "GloryCodexBoot.exe"
    executable.write_bytes(b"exe")
    calls = []
    bound = BoundLauncher(
        package_discoverer=lambda: (PACKAGE,),
        process_source=lambda: calls.append("process") or (_running(9444),),
        shell_launcher=(
            lambda target, arguments, working_directory:
            calls.append("shell")
        ),
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )

    running = bound.launch(
        LauncherBinding(
            kind="launcher",
            launcher_path=str(executable),
        )
    )

    assert running.debug_port == 9444
    assert calls[:2] == ["shell", "process"]


def test_shell_launch_failure_is_reported(tmp_path):
    executable = tmp_path / "GloryCodexBoot.exe"
    executable.write_bytes(b"exe")

    def fail_launch(target, arguments, working_directory):
        raise OSError("拒绝访问")

    bound = BoundLauncher(
        package_discoverer=lambda: (PACKAGE,),
        shell_launcher=fail_launch,
    )

    with pytest.raises(
        LauncherStartError,
        match="无法启动第三方启动器：拒绝访问",
    ):
        bound.launch(
            LauncherBinding(
                kind="launcher",
                launcher_path=str(executable),
            )
        )
