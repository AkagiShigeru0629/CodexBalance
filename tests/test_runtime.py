from pathlib import Path

from codex_balance import runtime
from codex_balance.runtime import (
    CodexPackage,
    ProcessInfo,
    RunningCodex,
    activate_codex,
    discover_codex_packages,
    extract_loopback_debug_port,
    find_running_codex,
    select_codex_package,
)


def _package(version: str, path: str = r"C:\Apps\Codex"):
    return CodexPackage(
        app_id=f"OpenAI.Codex_test!App_{version}",
        version=version,
        install_path=path,
    )


def test_selects_highest_installed_version():
    packages = [_package("1.2.9"), _package("1.10.1"), _package("1.10.0")]

    selected = select_codex_package(packages)

    assert selected is not None
    assert selected.version == "1.10.1"


def test_finds_store_codex_process():
    package = _package("1.0.0", r"C:\Apps\Codex")
    processes = [
        ProcessInfo(
            pid=321,
            executable=r"C:\Apps\Codex\Codex.exe",
            cmdline=(
                "Codex.exe --remote-debugging-address=127.0.0.1 "
                "--remote-debugging-port=9222"
            ),
        )
    ]

    running = find_running_codex([package], lambda: processes)

    assert running == RunningCodex(
        pid=321,
        executable=r"C:\Apps\Codex\Codex.exe",
        debug_port=9222,
    )


def test_extracts_loopback_debug_port():
    cmdline = (
        "Codex.exe --remote-debugging-address=127.0.0.1 "
        "--remote-debugging-port=9345"
    )
    assert extract_loopback_debug_port(cmdline) == 9345


def test_rejects_non_loopback_debug_address():
    assert (
        extract_loopback_debug_port(
            "Codex.exe --remote-debugging-address=0.0.0.0 "
            "--remote-debugging-port=9345"
        )
        is None
    )
    assert (
        extract_loopback_debug_port(
            "Codex.exe --remote-debugging-address=::1 --remote-debugging-port=9345"
        )
        is None
    )


def test_no_debug_port_is_reported():
    package = _package("1.0.0", r"C:\Apps\Codex")
    processes = [
        ProcessInfo(
            pid=444,
            executable=r"C:\Apps\Codex\Codex.exe",
            cmdline="Codex.exe",
        )
    ]

    running = find_running_codex([package], lambda: processes)

    assert running is not None
    assert running.debug_port is None


def test_skips_renderer_and_selects_main_codex_process():
    package = _package("1.0.0", r"C:\Apps\Codex")
    processes = [
        ProcessInfo(
            pid=100,
            executable=r"C:\Apps\Codex\Codex.exe",
            cmdline="Codex.exe",
        ),
        ProcessInfo(
            pid=900,
            executable=r"C:\Apps\Codex\Codex.exe",
            cmdline=(
                "Codex.exe --type=renderer "
                "--remote-debugging-address=127.0.0.1 "
                "--remote-debugging-port=9345"
            ),
        ),
    ]

    running = find_running_codex([package], lambda: processes)

    assert running is not None
    assert running.pid == 100
    assert running.debug_port is None


def test_finds_packaged_chatgpt_main_process():
    package = _package(
        "26.1201.5006.0",
        r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__abc",
    )
    executable = (
        r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__abc"
        r"\app\ChatGPT.exe"
    )
    processes = [
        ProcessInfo(
            pid=23236,
            executable=executable,
            cmdline=(
                f'"{executable}" --remote-debugging-address=127.0.0.1 '
                "--remote-debugging-port=2578"
            ),
        ),
        ProcessInfo(
            pid=10660,
            executable=executable,
            cmdline=(
                f'"{executable}" --type=renderer '
                "--remote-debugging-port=2578"
            ),
        ),
    ]

    running = find_running_codex([package], lambda: processes)

    assert running == RunningCodex(
        pid=23236,
        executable=executable,
        debug_port=2578,
    )


def test_finds_packaged_process_through_windowsapps_alias():
    package = _package(
        "26.1201.5006.0",
        r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__abc",
    )
    executable = (
        r"D:\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__abc"
        r"\app\ChatGPT.exe"
    )
    processes = [
        ProcessInfo(
            pid=23236,
            executable=executable,
            cmdline=(
                f'"{executable}" --remote-debugging-address=127.0.0.1 '
                "--remote-debugging-port=2578"
            ),
        )
    ]

    running = find_running_codex([package], lambda: processes)

    assert running == RunningCodex(
        pid=23236,
        executable=executable,
        debug_port=2578,
    )


def test_discovers_real_start_app_identifier(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "_query_appx_packages",
        lambda: [
            {
                "Name": "OpenAI.Codex",
                "PackageFullName": "OpenAI.Codex_1.0.0.0_x64__abc",
                "PackageFamilyName": "OpenAI.Codex_abc",
                "Version": "1.0.0.0",
                "InstallLocation": r"C:\Apps\Codex",
            }
        ],
    )
    monkeypatch.setattr(
        runtime,
        "_query_start_apps",
        lambda: [
            {"Name": "Codex", "AppID": "OpenAI.Codex_abc!ActualCodexApp"},
        ],
    )

    packages = discover_codex_packages()

    assert len(packages) == 1
    assert packages[0].app_id == "OpenAI.Codex_abc!ActualCodexApp"


def test_activation_arguments_are_exact(monkeypatch):
    package = _package("1.0.0")
    captured = {}

    def fake_activate(app_id, arguments):
        captured["app_id"] = app_id
        captured["arguments"] = arguments
        return 7788

    monkeypatch.setattr(runtime, "_activate_application", fake_activate)

    pid = activate_codex(package, 9222)

    assert pid == 7788
    assert captured == {
        "app_id": package.app_id,
        "arguments": (
            "--remote-debugging-address=127.0.0.1 --remote-debugging-port=9222"
        ),
    }
