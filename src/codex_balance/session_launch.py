from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from .runtime import CODEX_MAIN_PROCESS_NAMES, extract_loopback_debug_port
from .storage import atomic_write_text


@dataclass(frozen=True, slots=True)
class ProcessSnapshot:
    pid: int
    executable: str
    cmdline: str
    create_time: float


def psutil_process_snapshots() -> Iterable[ProcessSnapshot]:
    try:
        import psutil
    except ImportError:
        return ()
    result: list[ProcessSnapshot] = []
    for process in psutil.process_iter(
        ["pid", "name", "exe", "cmdline", "create_time"]
    ):
        try:
            info = process.info
            cmdline = info.get("cmdline") or []
            cmdline_text = (
                " ".join(str(part) for part in cmdline)
                if isinstance(cmdline, list)
                else str(cmdline)
            )
            result.append(
                ProcessSnapshot(
                    pid=int(info.get("pid") or 0),
                    executable=str(info.get("exe") or info.get("name") or ""),
                    cmdline=cmdline_text,
                    create_time=float(info.get("create_time") or 0.0),
                )
            )
        except (OSError, TypeError, ValueError):
            continue
    return result


def codex_main_snapshot(
    process_source: Callable[[], Iterable[ProcessSnapshot]] = psutil_process_snapshots,
) -> ProcessSnapshot | None:
    debuggable: list[ProcessSnapshot] = []
    fallback: list[ProcessSnapshot] = []
    try:
        processes = list(process_source())
    except Exception:
        return None
    for process in processes:
        name = Path(process.executable).name.casefold()
        if name not in CODEX_MAIN_PROCESS_NAMES:
            continue
        if re.search(r"--type(?:=|\s+)", process.cmdline, re.IGNORECASE):
            continue
        if extract_loopback_debug_port(process.cmdline) is not None:
            debuggable.append(process)
        else:
            fallback.append(process)
    if debuggable:
        return sorted(debuggable, key=lambda item: item.pid)[0]
    return None


def fingerprint(snapshot: ProcessSnapshot | None) -> str | None:
    if snapshot is None:
        return None
    return f"{snapshot.pid}:{int(snapshot.create_time * 1000)}"


def default_marker_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "CodexBalance" / "session-start-state.json"


def marker_status(path: Path) -> str:
    path = Path(path)
    if not path.exists():
        return "missing"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "corrupt"
    if not isinstance(payload, dict):
        return "corrupt"
    value = payload.get("fingerprint")
    if isinstance(value, str) and value:
        return "valid"
    return "corrupt"


def read_marker(path: Path) -> str | None:
    path = Path(path)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    value = payload.get("fingerprint")
    return str(value) if isinstance(value, str) and value else None


def write_marker(path: Path, value: str) -> None:
    atomic_write_text(
        Path(path),
        json.dumps({"fingerprint": value}, ensure_ascii=False),
    )


def should_start(current: str | None, marker: str | None) -> bool:
    return current is not None and current != marker


def monitor_is_running(
    executable: Path,
    process_source: Callable[[], Iterable[ProcessSnapshot]] = psutil_process_snapshots,
) -> bool:
    target = os.path.normcase(os.path.abspath(str(executable)))
    try:
        processes = list(process_source())
    except Exception:
        return False
    for process in processes:
        if Path(process.executable).name.casefold() != "codexbalance.exe":
            continue
        candidate = os.path.normcase(os.path.abspath(process.executable))
        if candidate == target:
            return True
    return False


def spawn_monitor(
    executable: Path,
    *,
    popen_factory: Callable = subprocess.Popen,
) -> None:
    executable = Path(executable)
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
    popen_factory(
        [str(executable)],
        cwd=str(executable.parent),
        creationflags=flags,
        close_fds=True,
    )


def run_session_start(
    *,
    marker_path: Path | None = None,
    executable: Path | None = None,
    process_source: Callable[[], Iterable[ProcessSnapshot]] = psutil_process_snapshots,
    spawn: Callable[[Path], None] = spawn_monitor,
) -> int:
    marker_path = marker_path or default_marker_path()
    executable = executable or Path(sys.executable)
    try:
        processes = list(process_source())
    except Exception:
        return 0
    source = lambda: processes
    current = fingerprint(codex_main_snapshot(source))
    if current is None or marker_status(marker_path) == "corrupt":
        return 0
    if not should_start(current, read_marker(marker_path)):
        return 0
    try:
        write_marker(marker_path, current)
    except OSError:
        return 0
    if monitor_is_running(executable, source):
        return 0
    try:
        spawn(executable)
    except Exception:
        return 0
    return 0
