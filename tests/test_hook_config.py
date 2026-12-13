import json
import sys
from pathlib import Path

import pytest

from codex_balance.hook_config import (
    HookConfigError,
    build_hook_payload,
    install_hook,
    remove_hook,
)


def test_install_hook_preserves_existing_hooks(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text(json.dumps({"hooks": {"SessionEnd": ["keep"]}}), encoding="utf-8")
    assert install_hook(path, Path(r"D:\CodexBalance\CodexBalance.exe")) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["hooks"]["SessionEnd"] == ["keep"]
    assert "SessionStart" in data["hooks"]


def test_remove_hook_preserves_other_session_start_hooks(tmp_path):
    path = tmp_path / "hooks.json"
    payload = {
        "hooks": {
            "SessionStart": ["other", build_hook_payload(Path(sys.executable))]
        }
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert remove_hook(path) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["hooks"]["SessionStart"] == ["other"]


def test_install_hook_raises_on_corrupt_config(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(HookConfigError):
        install_hook(path, Path("CodexBalance.exe"))


def test_remove_hook_preserves_other_session_start_hook_using_same_flag(tmp_path):
    path = tmp_path / "hooks.json"
    other = {
        "matcher": "startup",
        "hooks": [{"type": "command", "command": "other-tool --session-start"}],
    }
    payload = {"hooks": {"SessionStart": [other, build_hook_payload(Path(sys.executable))]}}
    path.write_text(json.dumps(payload), encoding="utf-8")

    assert remove_hook(path) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["hooks"]["SessionStart"] == [other]
