from pathlib import Path

from codex_balance.binding_cli import (
    BindingCommandResult,
    BindingCommands,
    run_binding_command,
)
from codex_balance.launcher_binding import BindingStore, LauncherBinding
from codex_balance.runtime import CodexPackage
from codex_balance.shortcuts import ShortcutAdoption, ShortcutInfo


PACKAGE = CodexPackage(
    app_id="OpenAI.Codex_test!App",
    version="1.0.0",
    install_path=r"C:\Apps\Codex",
)


class FakeShortcutService:
    def __init__(self, info=None, adoption=None):
        self.info = info
        self.adoption = adoption
        self.inspected = []
        self.adopted = []
        self.restored = []
        self.events = []

    def inspect(self, path):
        self.events.append(("inspect", Path(path)))
        self.inspected.append(Path(path))
        return self.info

    def adopt(self, path, wrapper_executable):
        self.events.append(("adopt", Path(path)))
        self.adopted.append((Path(path), Path(wrapper_executable)))
        return self.adoption

    def restore(self, adoption):
        self.events.append(("restore", adoption.shortcut_path))
        self.restored.append(adoption)


def _commands(tmp_path, shortcuts, store=None):
    return BindingCommands(
        store=store or BindingStore(tmp_path / "binding.json"),
        shortcut_service=shortcuts,
        package_discoverer=lambda: (PACKAGE,),
        wrapper_executable=tmp_path / "CodexBalance.exe",
    )


def test_bind_official_discovers_codex_and_saves_binding(tmp_path):
    commands = _commands(tmp_path, FakeShortcutService())

    result = commands.bind_official()

    assert result.ok is True
    assert result.binding == LauncherBinding(kind="official")
    assert commands.store.load() == LauncherBinding(kind="official")


def test_bind_launcher_lnk_resolves_target_and_arguments(tmp_path):
    shortcut = tmp_path / "Codex 荣耀启动.lnk"
    shortcut.write_bytes(b"shortcut")
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    target = launcher_dir / "GloryCodexBoot.exe"
    target.write_bytes(b"exe")
    info = ShortcutInfo(
        target=str(target),
        arguments="--profile 荣耀",
        working_directory=str(launcher_dir),
        icon_location=str(launcher_dir / "icon.ico"),
    )
    shortcuts = FakeShortcutService(info=info)
    commands = _commands(tmp_path, shortcuts)

    result = commands.bind_launcher(shortcut)

    assert result.ok is True
    assert result.binding == LauncherBinding(
        kind="launcher",
        launcher_path=info.target,
        arguments=info.arguments,
        working_directory=info.working_directory,
        shortcut_path=str(shortcut),
    )
    assert shortcuts.inspected == [shortcut]


def test_adopt_shortcut_saves_backup_and_fingerprint(tmp_path):
    shortcut = tmp_path / "Codex 荣耀启动.lnk"
    shortcut.write_bytes(b"shortcut")
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    target = launcher_dir / "GloryCodexBoot.exe"
    target.write_bytes(b"exe")
    adoption = ShortcutAdoption(
        shortcut_path=shortcut,
        backup_path=tmp_path / "backup.lnk",
        original_fingerprint="original",
        adopted_fingerprint="adopted",
        original=ShortcutInfo(
            target=str(target),
            arguments="--profile 荣耀",
            working_directory=str(launcher_dir),
            icon_location="",
        ),
    )
    shortcuts = FakeShortcutService(info=adoption.original, adoption=adoption)
    commands = _commands(tmp_path, shortcuts)

    result = commands.adopt_shortcut(shortcut)

    assert result.ok is True
    assert result.binding.shortcut_path == str(shortcut)
    assert result.binding.shortcut_backup_path == str(tmp_path / "backup.lnk")
    assert result.binding.shortcut_fingerprint == "adopted"
    assert shortcuts.adopted == [
        (shortcut, tmp_path / "CodexBalance.exe")
    ]


def test_restore_shortcut_clears_binding(tmp_path):
    shortcut = tmp_path / "Codex 荣耀启动.lnk"
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    target = launcher_dir / "GloryCodexBoot.exe"
    target.write_bytes(b"exe")
    store = BindingStore(tmp_path / "binding.json")
    store.save(
        LauncherBinding(
            kind="launcher",
            launcher_path=str(target),
            working_directory=str(launcher_dir),
            shortcut_path=str(shortcut),
            shortcut_backup_path=str(tmp_path / "backup.lnk"),
            shortcut_fingerprint="adopted",
        )
    )
    shortcuts = FakeShortcutService()
    commands = _commands(tmp_path, shortcuts, store=store)

    result = commands.restore_shortcut()

    assert result.ok is True
    assert len(shortcuts.restored) == 1
    assert store.load() is None


def test_run_binding_command_writes_machine_readable_result(tmp_path):
    result_path = tmp_path / "result.json"

    class FakeCommands:
        def bind_official(self):
            return BindingCommandResult(
                True,
                "已绑定官方 Codex",
                LauncherBinding(kind="official"),
            )

    exit_code = run_binding_command(
        ["CodexBalance.exe", "--bind-official"],
        wrapper_executable=tmp_path / "CodexBalance.exe",
        result_path=result_path,
        commands_factory=lambda **kwargs: FakeCommands(),
    )

    assert exit_code == 0
    assert '"ok": true' in result_path.read_text(encoding="utf-8")
    assert '"kind": "official"' in result_path.read_text(encoding="utf-8")


def test_run_binding_command_returns_none_for_non_binding_args(tmp_path):
    assert run_binding_command(
        ["CodexBalance.exe", "--smoke-test"],
        wrapper_executable=tmp_path / "CodexBalance.exe",
        result_path=tmp_path / "result.json",
        commands_factory=lambda **kwargs: None,
    ) is None


def test_bind_official_keeps_previous_shortcut_when_codex_is_missing(tmp_path):
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    target = launcher_dir / "GloryCodexBoot.exe"
    target.write_bytes(b"exe")
    old = LauncherBinding(
        kind="launcher",
        launcher_path=str(target),
        working_directory=str(launcher_dir),
        shortcut_path=str(tmp_path / "old.lnk"),
        shortcut_backup_path=str(tmp_path / "old-backup.lnk"),
        shortcut_fingerprint="old-adopted",
    )
    store = BindingStore(tmp_path / "binding.json")
    store.save(old)
    shortcuts = FakeShortcutService()
    commands = BindingCommands(
        store=store,
        shortcut_service=shortcuts,
        package_discoverer=lambda: (),
        wrapper_executable=tmp_path / "CodexBalance.exe",
    )

    result = commands.bind_official()

    assert result.ok is False
    assert shortcuts.restored == []
    assert store.load() == old


def test_adopt_shortcut_rolls_back_new_shortcut_when_binding_save_fails(tmp_path):
    shortcut = tmp_path / "Codex 荣耀启动.lnk"
    shortcut.write_bytes(b"shortcut")
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    target = launcher_dir / "GloryCodexBoot.exe"
    target.write_bytes(b"exe")
    adoption = ShortcutAdoption(
        shortcut_path=shortcut,
        backup_path=tmp_path / "backup.lnk",
        original_fingerprint="original",
        adopted_fingerprint="adopted",
        original=ShortcutInfo(
            target=str(target),
            arguments="",
            working_directory=str(launcher_dir),
            icon_location="",
        ),
    )
    shortcuts = FakeShortcutService(info=adoption.original, adoption=adoption)

    class FailingStore:
        def load(self):
            return None

        def save(self, binding):
            raise OSError("disk full")

        def clear(self):
            pass

    commands = BindingCommands(
        store=FailingStore(),
        shortcut_service=shortcuts,
        wrapper_executable=tmp_path / "CodexBalance.exe",
    )

    result = commands.adopt_shortcut(shortcut)

    assert result.ok is False
    assert shortcuts.restored == [adoption]
