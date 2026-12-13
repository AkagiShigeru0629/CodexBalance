from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

CODEX_MAIN_PROCESS_NAMES = frozenset({"codex.exe", "chatgpt.exe"})


@dataclass(frozen=True, slots=True)
class CodexPackage:
    app_id: str
    version: str
    install_path: str


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    pid: int
    executable: str
    cmdline: str


@dataclass(frozen=True, slots=True)
class RunningCodex:
    pid: int
    executable: str
    debug_port: int | None


def _version_key(version: str) -> tuple[tuple[int, object], ...]:
    parts: list[tuple[int, object]] = []
    for part in re.split(r"([0-9]+)", version):
        if not part:
            continue
        if part.isdigit():
            parts.append((1, int(part)))
        else:
            parts.append((0, part.lower()))
    return tuple(parts)


def select_codex_package(packages: Sequence[CodexPackage]) -> CodexPackage | None:
    return max(packages, key=lambda item: _version_key(item.version), default=None)


def _query_powershell_json(script: str):
    try:
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0 or not completed.stdout.strip():
        return None
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        return None


def _query_appx_packages():
    return _query_powershell_json(
        "Get-AppxPackage | "
        "Where-Object { $_.Name -match 'Codex' -or "
        "$_.PackageFullName -match 'Codex' } | "
        "Select-Object Name,PackageFullName,PackageFamilyName,Version,"
        "InstallLocation,ApplicationUserModelId | ConvertTo-Json -Compress"
    )


def _query_start_apps():
    return _query_powershell_json(
        "Get-StartApps | "
        "Where-Object { $_.Name -match 'Codex' -or $_.AppID -match 'Codex' } | "
        "Select-Object Name,AppID | ConvertTo-Json -Compress"
    )


def discover_codex_packages() -> tuple[CodexPackage, ...]:
    if sys.platform != "win32":
        return ()
    raw = _query_appx_packages()
    if raw is None:
        return ()
    records = raw if isinstance(raw, list) else [raw]
    start_apps_raw = _query_start_apps()
    start_apps = (
        start_apps_raw
        if isinstance(start_apps_raw, list)
        else ([start_apps_raw] if isinstance(start_apps_raw, dict) else [])
    )
    packages: list[CodexPackage] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        install_path = str(record.get("InstallLocation") or "").strip()
        if not install_path:
            continue
        family = str(record.get("PackageFamilyName") or "").strip()
        if not family:
            full_name = str(record.get("PackageFullName") or "").strip()
            name = str(record.get("Name") or "").strip()
            if full_name and name:
                family = f"{name}_{full_name.rsplit('_', 1)[-1]}"
        app_id = str(record.get("ApplicationUserModelId") or "").strip()
        matches = [
            str(item.get("AppID") or "").strip()
            for item in start_apps
            if isinstance(item, dict)
            and family
            and str(item.get("AppID") or "").startswith(f"{family}!")
        ]
        if matches:
            app_id = matches[0]
        if not app_id:
            continue
        packages.append(
            CodexPackage(
                app_id=app_id,
                version=str(record.get("Version") or "0"),
                install_path=install_path,
            )
        )
    return tuple(packages)


def _extract_option(command_line: str, name: str) -> str | None:
    pattern = re.compile(
        rf"{re.escape(name)}(?:=|\s+)(?:\"([^\"]+)\"|'([^']+)'|(\S+))",
        re.IGNORECASE,
    )
    match = pattern.search(command_line)
    if not match:
        return None
    return next((group for group in match.groups() if group), None)


def extract_loopback_debug_port(command_line: str) -> int | None:
    address = _extract_option(command_line, "--remote-debugging-address")
    port_text = _extract_option(command_line, "--remote-debugging-port")
    if address != "127.0.0.1" or not port_text:
        return None
    try:
        port = int(port_text, 10)
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


def _path_is_within(path: str, root: str) -> bool:
    try:
        candidate = os.path.normcase(os.path.abspath(path))
        base = os.path.normcase(os.path.abspath(root))
        return os.path.commonpath([candidate, base]) == base
    except (OSError, ValueError):
        return False


def _matches_install_path(path: str, root: str) -> bool:
    if _path_is_within(path, root):
        return True
    root_name = Path(os.path.normpath(root)).name.casefold()
    parts = Path(os.path.normcase(os.path.normpath(path))).parts
    for index, part in enumerate(parts[:-1]):
        if part.casefold() == "windowsapps":
            return parts[index + 1].casefold() == root_name
    return False


def find_running_codex(
    packages: Sequence[CodexPackage],
    process_source: Callable[[], Iterable[ProcessInfo]],
) -> RunningCodex | None:
    candidates: list[RunningCodex] = []
    roots = [item.install_path for item in packages]
    try:
        processes = process_source()
    except Exception:
        return None
    for process in processes:
        if (
            Path(process.executable).name.casefold()
            not in CODEX_MAIN_PROCESS_NAMES
        ):
            continue
        if re.search(r"--type(?:=|\s+)", process.cmdline, re.IGNORECASE):
            continue
        if roots and not any(
            _matches_install_path(process.executable, root) for root in roots
        ):
            continue
        candidates.append(
            RunningCodex(
                pid=int(process.pid),
                executable=process.executable,
                debug_port=extract_loopback_debug_port(process.cmdline),
            )
        )
    if not candidates:
        return None
    return sorted(
        candidates,
        key=lambda item: (item.debug_port is not None, item.pid),
        reverse=True,
    )[0]


def runtime_processes() -> Iterable[ProcessInfo]:
    try:
        import psutil
    except ImportError:
        return ()

    result: list[ProcessInfo] = []
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            info = process.info
            name = str(info.get("name") or "")
            executable = str(info.get("exe") or "")
            if (
                name.casefold() not in CODEX_MAIN_PROCESS_NAMES
                and Path(executable).name.casefold()
                not in CODEX_MAIN_PROCESS_NAMES
            ):
                continue
            cmdline = info.get("cmdline") or []
            result.append(
                ProcessInfo(
                    pid=int(info["pid"]),
                    executable=executable,
                    cmdline=" ".join(str(part) for part in cmdline),
                )
            )
        except (psutil.Error, KeyError, OSError):
            continue
    return tuple(result)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_string(cls, value: str) -> "_GUID":
        parsed = uuid.UUID(value)
        raw = parsed.bytes_le
        fields = cls.from_buffer_copy(raw)
        return fields


def _activate_application(app_id: str, arguments: str) -> int:
    if sys.platform != "win32":
        raise OSError("Codex 启动仅支持 Windows")

    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []

    init_result = ole32.CoInitializeEx(None, 0x2)
    should_uninitialize = init_result in (0, 1)
    manager = ctypes.c_void_p()
    clsid = _GUID.from_string("45BA127D-10A8-46EA-8AB7-56EA9078943C")
    interface_id = _GUID.from_string("2E941141-7F97-4756-BA1D-9DECDE894A3D")
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            0x4,
            ctypes.byref(interface_id),
            ctypes.byref(manager),
        )
        if hr < 0 or not manager.value:
            raise OSError(f"无法创建 Windows 应用激活接口：0x{hr & 0xFFFFFFFF:08X}")

        vtable = ctypes.cast(
            manager, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        activate = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        )(vtable[3])
        process_id = ctypes.c_uint32()
        result = activate(manager, app_id, arguments, 0, ctypes.byref(process_id))
        if result < 0:
            raise OSError(f"启动 Codex 失败：0x{result & 0xFFFFFFFF:08X}")
        return int(process_id.value)
    finally:
        if manager.value:
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
                ctypes.cast(
                    manager, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
                ).contents[2]
            )
            release(manager)
        if should_uninitialize:
            ole32.CoUninitialize()


def activate_codex(package: CodexPackage, debug_port: int) -> int:
    if not 1 <= int(debug_port) <= 65535:
        raise ValueError("debug_port must be between 1 and 65535")
    arguments = (
        "--remote-debugging-address=127.0.0.1 "
        f"--remote-debugging-port={int(debug_port)}"
    )
    return _activate_application(package.app_id, arguments)
