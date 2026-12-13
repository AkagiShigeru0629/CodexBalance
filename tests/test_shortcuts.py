from pathlib import Path

import pytest

from codex_balance.shortcuts import (
    PowerShellShortcutBackend,
    ShortcutChangedError,
    ShortcutInfo,
    ShortcutService,
)


class FakeShortcutBackend:
    def __init__(self, info: ShortcutInfo) -> None:
        self.info = info
        self.writes: list[tuple[Path, ShortcutInfo]] = []
        self.app_ids: dict[Path, str] = {}

    def inspect(self, path: Path) -> ShortcutInfo:
        return self.info

    def write(self, path: Path, info: ShortcutInfo) -> None:
        self.writes.append((path, info))
        path.write_bytes(b"adopted-wrapper")

    def set_app_user_model_id(self, path: Path, app_id: str) -> None:
        self.app_ids[path] = app_id

    def get_app_user_model_id(self, path: Path) -> str:
        return self.app_ids.get(path, "")


def _shortcut(tmp_path: Path) -> Path:
    path = tmp_path / "Codex 荣耀启动.lnk"
    path.write_bytes(b"original-shortcut")
    return path


def _service(tmp_path: Path, backend: FakeShortcutBackend) -> ShortcutService:
    return ShortcutService(tmp_path / "backups", backend=backend)


def test_adopt_shortcut_backs_up_bytes_and_writes_wrapper(tmp_path):
    shortcut = _shortcut(tmp_path)
    wrapper = tmp_path / "CodexBalance.exe"
    wrapper.write_bytes(b"wrapper")
    backend = FakeShortcutBackend(
        ShortcutInfo(
            target=r"D:\工具 目录\GloryCodexBoot.exe",
            arguments="--profile 荣耀",
            working_directory=r"D:\工具 目录",
            icon_location=r"D:\工具 目录\icon.ico",
        )
    )

    adoption = _service(tmp_path, backend).adopt(shortcut, wrapper)

    assert adoption.backup_path.read_bytes() == b"original-shortcut"
    assert backend.writes == [
        (
            shortcut,
            ShortcutInfo(
                target=str(wrapper),
                arguments="--launch-bound",
                working_directory=str(wrapper.parent),
                icon_location=r"D:\工具 目录\icon.ico",
            ),
        )
    ]
    assert backend.app_ids[shortcut] == "CodexBalance.Overlay"


def test_adopt_preserves_icon_and_original_launcher_info(tmp_path):
    shortcut = _shortcut(tmp_path)
    wrapper = tmp_path / "CodexBalance.exe"
    wrapper.write_bytes(b"wrapper")
    original = ShortcutInfo(
        target=r"D:\工具 目录\GloryCodexBoot.exe",
        arguments="--profile 荣耀",
        working_directory=r"D:\工具 目录",
        icon_location=r"D:\工具 目录\icon.ico",
    )

    adoption = _service(tmp_path, FakeShortcutBackend(original)).adopt(
        shortcut,
        wrapper,
    )

    assert adoption.original == original
    assert adoption.original_fingerprint != adoption.adopted_fingerprint


def test_restore_shortcut_restores_backup(tmp_path):
    shortcut = _shortcut(tmp_path)
    wrapper = tmp_path / "CodexBalance.exe"
    wrapper.write_bytes(b"wrapper")
    service = _service(
        tmp_path,
        FakeShortcutBackend(
            ShortcutInfo(
                target=r"D:\GloryCodexBoot.exe",
                arguments="",
                working_directory=r"D:\工作",
                icon_location="",
            )
        ),
    )
    adoption = service.adopt(shortcut, wrapper)

    service.restore(adoption)

    assert shortcut.read_bytes() == b"original-shortcut"


def test_restore_refuses_shortcut_changed_after_adoption(tmp_path):
    shortcut = _shortcut(tmp_path)
    wrapper = tmp_path / "CodexBalance.exe"
    wrapper.write_bytes(b"wrapper")
    service = _service(
        tmp_path,
        FakeShortcutBackend(
            ShortcutInfo(
                target=r"D:\GloryCodexBoot.exe",
                arguments="",
                working_directory=r"D:\工作",
                icon_location="",
            )
        ),
    )
    adoption = service.adopt(shortcut, wrapper)
    shortcut.write_bytes(b"user-changed")

    with pytest.raises(ShortcutChangedError):
        service.restore(adoption)

    assert shortcut.read_bytes() == b"user-changed"


def test_service_rejects_non_shortcut_path(tmp_path):
    executable = tmp_path / "GloryCodexBoot.exe"
    executable.write_bytes(b"exe")
    service = _service(
        tmp_path,
        FakeShortcutBackend(
            ShortcutInfo("", "", "", ""),
        ),
    )

    with pytest.raises(ValueError):
        service.inspect(executable)


def test_windows_shortcut_backend_round_trips_chinese_paths(tmp_path):
    shortcut = tmp_path / "工具 目录" / "Codex 荣耀启动.lnk"
    shortcut.parent.mkdir()
    working_directory = tmp_path / "工作 目录"
    working_directory.mkdir()
    target = working_directory / "Glory Codex.exe"
    target.write_bytes(b"exe")
    backend = PowerShellShortcutBackend()
    expected = ShortcutInfo(
        target=str(target),
        arguments="--profile 荣耀",
        working_directory=str(working_directory),
        icon_location=",0",
    )

    backend.write(shortcut, expected)

    assert backend.inspect(shortcut) == expected


def test_windows_shortcut_backend_round_trips_app_user_model_id(tmp_path):
    shortcut = tmp_path / "Codex 荣耀启动.lnk"
    target = tmp_path / "CodexBalance.exe"
    target.write_bytes(b"exe")
    backend = PowerShellShortcutBackend()
    backend.write(
        shortcut,
        ShortcutInfo(
            target=str(target),
            arguments="--launch-bound",
            working_directory=str(tmp_path),
            icon_location="D:\\Glory\\app-icon.ico,0",
        ),
    )

    backend.set_app_user_model_id(shortcut, "CodexBalance.MetadataTest")

    assert (
        backend.get_app_user_model_id(shortcut)
        == "CodexBalance.MetadataTest"
    )
