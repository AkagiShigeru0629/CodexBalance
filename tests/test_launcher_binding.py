import json

import pytest

from codex_balance.launcher_binding import (
    BindingError,
    BindingStore,
    LauncherBinding,
)


def test_binding_store_round_trips_official_binding(tmp_path):
    store = BindingStore(tmp_path / "launcher-binding.json")
    binding = LauncherBinding(kind="official")

    store.save(binding)

    assert store.load() == binding


def test_binding_store_round_trips_launcher_binding(tmp_path):
    launcher_dir = tmp_path / "工具 目录"
    launcher_dir.mkdir()
    launcher = launcher_dir / "GloryCodexBoot.exe"
    launcher.write_bytes(b"launcher")
    binding = LauncherBinding(
        kind="launcher",
        launcher_path=str(launcher),
        arguments="--profile 荣耀",
        working_directory=str(launcher_dir),
        shortcut_path=r"C:\Users\User\Desktop\Codex 荣耀启动.lnk",
        shortcut_backup_path=(
            r"C:\Users\User\AppData\Local\CodexBalance\shortcuts\abc.lnk"
        ),
        shortcut_fingerprint="abc123",
    )
    store = BindingStore(tmp_path / "launcher-binding.json")

    store.save(binding)

    assert store.load() == binding


def test_binding_store_loads_missing_launcher_for_safe_restore(tmp_path):
    path = tmp_path / "launcher-binding.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "launcher",
                "launcher_path": str(tmp_path / "missing.exe"),
            }
        ),
        encoding="utf-8",
    )
    store = BindingStore(path)

    binding = store.load()

    assert binding is not None
    assert binding.launcher_path == str(tmp_path / "missing.exe")


def test_binding_store_returns_none_for_corrupt_json(tmp_path):
    path = tmp_path / "launcher-binding.json"
    path.write_text("{", encoding="utf-8")

    assert BindingStore(path).load() is None


def test_binding_store_rejects_invalid_binding_on_save(tmp_path):
    store = BindingStore(tmp_path / "launcher-binding.json")
    binding = LauncherBinding(
        kind="launcher",
        launcher_path=str(tmp_path / "missing.exe"),
    )

    with pytest.raises(BindingError):
        store.save(binding)


def test_binding_store_clear_removes_file(tmp_path):
    path = tmp_path / "launcher-binding.json"
    store = BindingStore(path)
    store.save(LauncherBinding(kind="official"))

    store.clear()

    assert path.exists() is False
    assert store.load() is None
