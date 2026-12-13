from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .storage import atomic_write_text

BindingKind = Literal["official", "launcher"]
SCHEMA_VERSION = 1


class BindingError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class LauncherBinding:
    kind: BindingKind
    launcher_path: str | None = None
    arguments: str = ""
    working_directory: str | None = None
    shortcut_path: str | None = None
    shortcut_backup_path: str | None = None
    shortcut_fingerprint: str | None = None

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": SCHEMA_VERSION,
            "kind": self.kind,
            "launcher_path": self.launcher_path,
            "arguments": self.arguments,
            "working_directory": self.working_directory,
            "shortcut_path": self.shortcut_path,
            "shortcut_backup_path": self.shortcut_backup_path,
            "shortcut_fingerprint": self.shortcut_fingerprint,
        }


def _optional_string(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BindingError(f"{field} must be a string or null")
    return value


def _binding_from_payload(
    payload: object,
    *,
    validate_paths: bool,
) -> LauncherBinding:
    if not isinstance(payload, dict):
        raise BindingError("binding payload must be an object")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise BindingError("unsupported binding schema version")

    kind = payload.get("kind")
    if kind not in {"official", "launcher"}:
        raise BindingError("binding kind is invalid")

    arguments = payload.get("arguments", "")
    if not isinstance(arguments, str):
        raise BindingError("arguments must be a string")

    binding = LauncherBinding(
        kind=kind,
        launcher_path=_optional_string(payload.get("launcher_path"), "launcher_path"),
        arguments=arguments,
        working_directory=_optional_string(
            payload.get("working_directory"),
            "working_directory",
        ),
        shortcut_path=_optional_string(payload.get("shortcut_path"), "shortcut_path"),
        shortcut_backup_path=_optional_string(
            payload.get("shortcut_backup_path"),
            "shortcut_backup_path",
        ),
        shortcut_fingerprint=_optional_string(
            payload.get("shortcut_fingerprint"),
            "shortcut_fingerprint",
        ),
    )
    _validate_binding(binding, validate_paths=validate_paths)
    return binding


def _validate_binding(
    binding: LauncherBinding,
    *,
    validate_paths: bool,
) -> None:
    if binding.kind not in {"official", "launcher"}:
        raise BindingError("binding kind is invalid")
    if binding.kind == "official":
        if binding.launcher_path is not None:
            raise BindingError("official binding must not contain a launcher path")
        return
    if not binding.launcher_path:
        raise BindingError("launcher binding requires a launcher path")
    launcher = Path(binding.launcher_path)
    if not launcher.is_absolute():
        raise BindingError("launcher path must be absolute")
    if validate_paths and not launcher.is_file():
        raise BindingError("launcher path is missing or not a file")
    if (
        validate_paths
        and binding.working_directory is not None
        and not Path(binding.working_directory).is_dir()
    ):
        raise BindingError("working directory is missing or not a directory")


class BindingStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> LauncherBinding | None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return _binding_from_payload(payload, validate_paths=False)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, BindingError):
            return None

    def save(self, binding: LauncherBinding) -> None:
        _validate_binding(binding, validate_paths=True)
        try:
            atomic_write_text(
                self.path,
                json.dumps(binding.to_payload(), ensure_ascii=False, indent=2) + "\n",
            )
        except OSError as exc:
            raise BindingError(f"无法写入启动器绑定：{exc}") from exc

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError as exc:
            raise BindingError(f"无法删除启动器绑定：{exc}") from exc
