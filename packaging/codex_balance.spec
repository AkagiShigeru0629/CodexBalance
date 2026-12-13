from pathlib import Path

project_root = Path(SPECPATH).parent
resources = project_root / "src" / "codex_balance" / "resources"
datas = [
    (str(resources / "overlay.js"), "codex_balance/resources"),
    (str(resources / "overlay.css"), "codex_balance/resources"),
    (str(resources / "icon.ico"), "codex_balance/resources"),
]

a = Analysis(
    [str(project_root / "src" / "codex_balance" / "__main__.py")],
    pathex=[str(project_root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "PySide6.QtWebSockets",
        "PySide6.QtQml",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CodexBalanceOverlay",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(resources / "icon.ico"),
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="CodexBalanceRuntime",
)
