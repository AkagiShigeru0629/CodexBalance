from pathlib import Path

from codex_balance import session_launch
from codex_balance.session_launch import (
    marker_status,
    ProcessSnapshot,
    codex_main_snapshot,
    fingerprint,
    read_marker,
    run_session_start,
    should_start,
    write_marker,
)


def test_codex_main_snapshot_prefers_debug_port_process():
    snapshots = [
        ProcessSnapshot(10, r"C:\Apps\Codex\codex.exe", "--session", 100.0),
        ProcessSnapshot(
            20,
            r"C:\Apps\Codex\ChatGPT.exe",
            "--remote-debugging-address=127.0.0.1 --remote-debugging-port=5196",
            200.0,
        ),
    ]
    assert codex_main_snapshot(lambda: snapshots).pid == 20


def test_fingerprint_changes_with_pid_or_create_time():
    first = ProcessSnapshot(20, "ChatGPT.exe", "", 200.0)
    assert fingerprint(first) != fingerprint(ProcessSnapshot(21, "ChatGPT.exe", "", 200.0))
    assert fingerprint(first) != fingerprint(ProcessSnapshot(20, "ChatGPT.exe", "", 201.0))


def test_should_start_only_when_current_differs_from_marker():
    assert should_start("new", "old") is True
    assert should_start("same", "same") is False
    assert should_start(None, "old") is False


def test_read_marker_returns_none_for_corrupt_json(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{", encoding="utf-8")
    assert read_marker(path) is None


def test_run_session_start_does_not_spawn_for_same_fingerprint(tmp_path):
    marker = tmp_path / "state.json"
    write_marker(marker, "20:200000")
    spawned = []
    run_session_start(
        marker_path=marker,
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [ProcessSnapshot(20, "ChatGPT.exe", "", 200.0)],
        spawn=lambda path: spawned.append(path),
    )
    assert spawned == []


def test_run_session_start_spawns_for_new_fingerprint(tmp_path):
    marker = tmp_path / "state.json"
    spawned = []
    run_session_start(
        marker_path=marker,
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [
            ProcessSnapshot(
                21,
                r"C:\Apps\Codex\ChatGPT.exe",
                "--remote-debugging-address=127.0.0.1 --remote-debugging-port=5196",
                200.0,
            )
        ],
        spawn=lambda path: spawned.append(path),
    )
    assert spawned == [Path("CodexBalance.exe")]
    assert read_marker(marker) == "21:200000"


def test_run_session_start_does_not_spawn_when_monitor_running(tmp_path):
    marker = tmp_path / "state.json"
    spawned = []
    processes = [
        ProcessSnapshot(21, "ChatGPT.exe", "", 200.0),
        ProcessSnapshot(99, r"D:\CodexBalance\CodexBalance.exe", "", 300.0),
    ]
    run_session_start(
        marker_path=marker,
        executable=Path(r"D:\CodexBalance\CodexBalance.exe"),
        process_source=lambda: processes,
        spawn=lambda path: spawned.append(path),
    )
    assert spawned == []


def test_marker_status_distinguishes_corrupt_from_missing(tmp_path):
    missing = tmp_path / "missing.json"
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{", encoding="utf-8")
    valid = tmp_path / "valid.json"
    write_marker(valid, "20:200000")

    assert marker_status(missing) == "missing"
    assert marker_status(corrupt) == "corrupt"
    assert marker_status(valid) == "valid"


def test_run_session_start_does_not_spawn_for_corrupt_marker(tmp_path):
    marker = tmp_path / "state.json"
    marker.write_text("{", encoding="utf-8")
    spawned = []

    result = run_session_start(
        marker_path=marker,
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [
            ProcessSnapshot(
                21,
                r"C:\Apps\Codex\ChatGPT.exe",
                "--remote-debugging-address=127.0.0.1 --remote-debugging-port=5196",
                200.0,
            )
        ],
        spawn=lambda path: spawned.append(path),
    )

    assert result == 0
    assert spawned == []
    assert marker.read_text(encoding="utf-8") == "{"


def test_codex_main_snapshot_ignores_conversation_subprocess_without_debug_port():
    snapshots = [
        ProcessSnapshot(10, r"C:\Apps\Codex\codex.exe", "--session abc", 100.0)
    ]
    assert codex_main_snapshot(lambda: snapshots) is None


def test_run_session_start_returns_zero_when_spawn_fails(tmp_path):
    def failing_spawn(path):
        raise RuntimeError("spawn failed")

    result = run_session_start(
        marker_path=tmp_path / "state.json",
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [
            ProcessSnapshot(
                21,
                r"C:\Apps\Codex\ChatGPT.exe",
                "--remote-debugging-address=127.0.0.1 --remote-debugging-port=5196",
                200.0,
            )
        ],
        spawn=failing_spawn,
    )

    assert result == 0


def test_run_session_start_returns_zero_when_marker_write_fails(tmp_path, monkeypatch):
    def failing_write(path, value):
        raise OSError("read-only")

    monkeypatch.setattr(session_launch, "write_marker", failing_write)
    result = run_session_start(
        marker_path=tmp_path / "state.json",
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [
            ProcessSnapshot(
                21,
                r"C:\Apps\Codex\ChatGPT.exe",
                "--remote-debugging-address=127.0.0.1 --remote-debugging-port=5196",
                200.0,
            )
        ],
        spawn=lambda path: None,
    )

    assert result == 0
