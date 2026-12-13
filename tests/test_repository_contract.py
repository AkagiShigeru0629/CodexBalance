import subprocess
from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_license_exists():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "THE SOFTWARE IS PROVIDED" in license_text


def test_readme_documents_windows_only():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Windows 10" in readme
    assert "Windows 11" in readme
    assert "x64" in readme
    assert "不支持 macOS" in readme


def test_readme_documents_smart_screen_risk():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "SmartScreen" in readme
    assert "代码签名" in readme


def test_build_script_builds_windowed_exe():
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts" / "build.ps1"),
            "-DryRun",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "WINDOWED=TRUE" in completed.stdout
    assert "codex_balance.spec" in completed.stdout
    assert "CodexBalance" in completed.stdout
    spec = (ROOT / "packaging" / "codex_balance.spec").read_text(encoding="utf-8")
    assert "console=False" in spec


def test_install_script_does_not_replace_official_shortcut():
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts" / "install-shortcut.ps1"),
            "-DryRun",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "Codex Balance.lnk" in completed.stdout
    assert "Codex.exe" not in completed.stdout
    assert "dist\\CodexBalanceRuntime\\CodexBalanceOverlay.exe" in completed.stdout


def test_build_and_secret_files_are_gitignored():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in ("build/", "dist/", ".venv/", ".env", "*.log", "secrets.*"):
        assert entry in ignored
