from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HOOK_MATCHER = "startup|resume"


class HookConfigError(RuntimeError):
    pass


def _hook_command(executable: Path) -> str:
    return subprocess.list2cmdline([str(executable), "--session-start"])


def build_hook_payload(executable: Path) -> dict[str, object]:
    command = _hook_command(Path(executable))
    return {
        "matcher": HOOK_MATCHER,
        "hooks": [
            {
                "type": "command",
                "command": command,
                "commandWindows": command,
                "timeout": 5,
            }
        ],
    }


def _is_our_hook(entry: object) -> bool:
    if not isinstance(entry, Mapping):
        return False
    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return False
    expected = _hook_command(Path(sys.executable)).casefold()
    for hook in hooks:
        if not isinstance(hook, Mapping):
            continue
        for key in ("command", "commandWindows"):
            command = hook.get(key)
            if isinstance(command, str) and command.casefold() == expected:
                return True
    return False


def _load(path: Path) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return {"hooks": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HookConfigError(f"无法读取 hook 配置：{exc}") from exc
    if not isinstance(payload, dict):
        raise HookConfigError("hook 配置顶层必须是对象")
    hooks = payload.get("hooks", {})
    if not isinstance(hooks, dict):
        raise HookConfigError("hook 配置的 hooks 必须是对象")
    return payload


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def install_hook(config_path: Path, executable: Path) -> bool:
    payload = _load(config_path)
    hooks = payload.setdefault("hooks", {})
    entries = hooks.setdefault("SessionStart", [])
    if not isinstance(entries, list):
        raise HookConfigError("SessionStart 必须是数组")
    replacement = build_hook_payload(Path(executable))
    matches = [index for index, entry in enumerate(entries) if _is_our_hook(entry)]
    if matches:
        entries[matches[0]] = replacement
        for index in reversed(matches[1:]):
            del entries[index]
    else:
        entries.append(replacement)
    _write_atomic(config_path, payload)
    return True


def remove_hook(config_path: Path) -> bool:
    if not Path(config_path).exists():
        return False
    payload = _load(config_path)
    hooks = payload.get("hooks", {})
    entries = hooks.get("SessionStart")
    if not isinstance(entries, list):
        return False
    kept = [entry for entry in entries if not _is_our_hook(entry)]
    if len(kept) == len(entries):
        return False
    hooks["SessionStart"] = kept
    _write_atomic(config_path, payload)
    return True
