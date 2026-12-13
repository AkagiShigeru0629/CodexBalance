from pathlib import Path

from codex_balance import storage


def test_atomic_write_text_writes_and_removes_temporary_file(tmp_path):
    path = tmp_path / "result.json"

    storage.atomic_write_text(path, "hello")

    assert path.read_text(encoding="utf-8") == "hello"
    assert not (tmp_path / "result.json.tmp").exists()


def test_atomic_write_text_falls_back_when_replace_crosses_devices(
    tmp_path,
    monkeypatch,
):
    path = tmp_path / "result.json"

    def cross_device(source, destination):
        raise OSError(17, "cross-device link")

    monkeypatch.setattr(storage.os, "replace", cross_device)

    storage.atomic_write_text(path, "fallback")

    assert path.read_text(encoding="utf-8") == "fallback"
    assert not (tmp_path / "result.json.tmp").exists()
