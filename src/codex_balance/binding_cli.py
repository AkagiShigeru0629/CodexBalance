from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .launcher_binding import BindingStore, LauncherBinding
from .runtime import CodexPackage, discover_codex_packages, select_codex_package
from .shortcuts import (
    ShortcutAdoption,
    ShortcutInfo,
    ShortcutService,
)
from .storage import atomic_write_text


@dataclass(frozen=True, slots=True)
class BindingCommandResult:
    ok: bool
    message: str
    binding: LauncherBinding | None = None

    def payload(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "message": self.message,
            "binding": (
                self.binding.to_payload()
                if self.binding is not None
                else None
            ),
        }


class BindingCommands:
    def __init__(
        self,
        *,
        store: BindingStore,
        shortcut_service: ShortcutService,
        wrapper_executable: Path,
        package_discoverer: Callable[[], tuple[CodexPackage, ...]] = (
            discover_codex_packages
        ),
    ) -> None:
        self.store = store
        self.shortcut_service = shortcut_service
        self.wrapper_executable = Path(wrapper_executable)
        self._package_discoverer = package_discoverer

    def bind_official(self) -> BindingCommandResult:
        try:
            package = select_codex_package(tuple(self._package_discoverer()))
            if package is None:
                return BindingCommandResult(
                    False,
                    "未找到 Microsoft Store 版 Codex",
                )
            binding = LauncherBinding(kind="official")
            self._save_and_restore_previous(binding)
            return BindingCommandResult(
                True,
                "已绑定官方 Codex",
                binding,
            )
        except Exception as exc:
            return BindingCommandResult(False, str(exc))

    def bind_launcher(self, path: Path) -> BindingCommandResult:
        try:
            binding = self._binding_from_launcher_path(Path(path))
            self._save_and_restore_previous(binding)
            return BindingCommandResult(
                True,
                "已保存启动器绑定",
                binding,
            )
        except Exception as exc:
            return BindingCommandResult(False, str(exc))

    def adopt_shortcut(self, path: Path) -> BindingCommandResult:
        try:
            shortcut = Path(path)
            current = self.store.load()
            if (
                current is not None
                and current.shortcut_path
                and Path(current.shortcut_path) == shortcut
                and current.shortcut_backup_path
                and current.shortcut_fingerprint
            ):
                return BindingCommandResult(
                    True,
                    "快捷方式已经接管",
                    current,
                )
            info = self.shortcut_service.inspect(shortcut)
            if not info.target:
                raise ValueError("快捷方式没有启动目标")
            adoption = self.shortcut_service.adopt(
                shortcut,
                self.wrapper_executable,
            )
            binding = LauncherBinding(
                kind="launcher",
                launcher_path=adoption.original.target,
                arguments=adoption.original.arguments,
                working_directory=self._working_directory(
                    adoption.original,
                    shortcut,
                ),
                shortcut_path=str(adoption.shortcut_path),
                shortcut_backup_path=str(adoption.backup_path),
                shortcut_fingerprint=adoption.adopted_fingerprint,
            )
            previous_adoption = self._adoption_from_binding(current)
            try:
                self.store.save(binding)
            except Exception:
                self.shortcut_service.restore(adoption)
                raise
            if previous_adoption is not None:
                try:
                    self.shortcut_service.restore(previous_adoption)
                except Exception:
                    self.shortcut_service.restore(adoption)
                    if current is not None:
                        self.store.save(current)
                    else:
                        self.store.clear()
                    raise
            return BindingCommandResult(
                True,
                "已备份并接管快捷方式",
                binding,
            )
        except Exception as exc:
            return BindingCommandResult(False, str(exc))

    def restore_shortcut(self) -> BindingCommandResult:
        try:
            binding = self.store.load()
            if binding is None:
                return BindingCommandResult(False, "没有启动器绑定")
            adoption = self._adoption_from_binding(binding)
            if adoption is None:
                return BindingCommandResult(
                    False,
                    "当前绑定没有可恢复的快捷方式",
                )
            self.shortcut_service.restore(adoption)
            self.store.clear()
            return BindingCommandResult(True, "已恢复原快捷方式")
        except Exception as exc:
            return BindingCommandResult(False, str(exc))

    def _binding_from_launcher_path(self, path: Path) -> LauncherBinding:
        if path.suffix.casefold() == ".exe":
            if not path.is_file():
                raise ValueError("启动器不存在")
            return LauncherBinding(
                kind="launcher",
                launcher_path=str(path),
                working_directory=str(path.parent),
            )
        if path.suffix.casefold() != ".lnk" or not path.is_file():
            raise ValueError("启动器必须是 .exe 或已存在的 .lnk")
        info = self.shortcut_service.inspect(path)
        if not info.target:
            raise ValueError("快捷方式没有启动目标")
        return LauncherBinding(
            kind="launcher",
            launcher_path=info.target,
            arguments=info.arguments,
            working_directory=self._working_directory(info, path),
            shortcut_path=str(path),
        )

    @staticmethod
    def _working_directory(info: ShortcutInfo, shortcut: Path) -> str:
        if info.working_directory and Path(info.working_directory).is_dir():
            return info.working_directory
        target_parent = Path(info.target).parent
        if target_parent.is_dir():
            return str(target_parent)
        return str(shortcut.parent)

    def _save_and_restore_previous(self, binding: LauncherBinding) -> None:
        previous = self.store.load()
        previous_adoption = self._adoption_from_binding(previous)
        self.store.save(binding)
        if previous_adoption is None:
            return
        try:
            self.shortcut_service.restore(previous_adoption)
        except Exception:
            if previous is not None:
                self.store.save(previous)
            else:
                self.store.clear()
            raise

    @staticmethod
    def _adoption_from_binding(
        binding: LauncherBinding | None,
    ) -> ShortcutAdoption | None:
        if (
            binding is None
            or not binding.shortcut_path
            or not binding.shortcut_backup_path
            or not binding.shortcut_fingerprint
        ):
            return None
        return ShortcutAdoption(
            shortcut_path=Path(binding.shortcut_path),
            backup_path=Path(binding.shortcut_backup_path),
            original_fingerprint="",
            adopted_fingerprint=binding.shortcut_fingerprint,
            original=ShortcutInfo(
                target=binding.launcher_path or "",
                arguments=binding.arguments,
                working_directory=binding.working_directory or "",
                icon_location="",
            ),
        )


def write_result(path: Path, result: BindingCommandResult) -> None:
    atomic_write_text(
        Path(path),
        json.dumps(result.payload(), ensure_ascii=False, indent=2) + "\n",
    )


def default_result_path() -> Path:
    base = Path(
        os.environ.get("LOCALAPPDATA")
        or (Path.home() / "AppData" / "Local")
    )
    return base / "CodexBalance" / "binding-command-result.json"


def run_binding_command(
    args: list[str],
    *,
    wrapper_executable: Path,
    result_path: Path | None = None,
    commands_factory: Callable = BindingCommands,
) -> int | None:
    command: str | None = None
    target: Path | None = None
    if "--bind-official" in args:
        command = "bind_official"
    elif "--bind-launcher" in args:
        index = args.index("--bind-launcher")
        if index + 1 >= len(args):
            command = "invalid"
        else:
            command = "bind_launcher"
            target = Path(args[index + 1])
    elif "--adopt-shortcut" in args:
        index = args.index("--adopt-shortcut")
        if index + 1 >= len(args):
            command = "invalid"
        else:
            command = "adopt_shortcut"
            target = Path(args[index + 1])
    elif "--restore-shortcut" in args:
        command = "restore_shortcut"
    if command is None:
        return None

    result_path = Path(result_path) if result_path is not None else default_result_path()
    try:
        if command == "invalid":
            result = BindingCommandResult(False, "绑定命令缺少路径参数")
        else:
            base = Path(
                os.environ.get("LOCALAPPDATA")
                or (Path.home() / "AppData" / "Local")
            )
            app_data = base / "CodexBalance"
            commands = commands_factory(
                store=BindingStore(app_data / "launcher-binding.json"),
                shortcut_service=ShortcutService(app_data / "shortcuts"),
                wrapper_executable=Path(wrapper_executable),
            )
            if target is None:
                result = getattr(commands, command)()
            else:
                result = getattr(commands, command)(target)
        write_result(result_path, result)
        print(result.message)
        return 0 if result.ok else 1
    except Exception as exc:
        result = BindingCommandResult(False, str(exc))
        write_result(result_path, result)
        print(result.message)
        return 1
