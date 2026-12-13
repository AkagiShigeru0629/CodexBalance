from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


APP_USER_MODEL_ID = "CodexBalance.Overlay"


class ShortcutError(RuntimeError):
    pass


class ShortcutChangedError(ShortcutError):
    pass


@dataclass(frozen=True, slots=True)
class ShortcutInfo:
    target: str
    arguments: str
    working_directory: str
    icon_location: str


@dataclass(frozen=True, slots=True)
class ShortcutAdoption:
    shortcut_path: Path
    backup_path: Path
    original_fingerprint: str
    adopted_fingerprint: str
    original: ShortcutInfo


class ShortcutBackend(Protocol):
    def inspect(self, path: Path) -> ShortcutInfo:
        ...

    def write(self, path: Path, info: ShortcutInfo) -> None:
        ...

    def set_app_user_model_id(self, path: Path, app_id: str) -> None:
        ...

    def get_app_user_model_id(self, path: Path) -> str:
        ...


class PowerShellShortcutBackend:
    def _run(self, script: str, **values: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(values)
        try:
            return subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                check=False,
                env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ShortcutError(f"无法运行 Windows 快捷方式接口：{exc}") from exc

    def inspect(self, path: Path) -> ShortcutInfo:
        completed = self._run(
            "$utf8 = New-Object System.Text.UTF8Encoding($false); "
            "[Console]::OutputEncoding = $utf8; "
            "$OutputEncoding = $utf8; "
            "$shell = New-Object -ComObject WScript.Shell; "
            "$item = $shell.CreateShortcut($env:CODEX_BALANCE_SHORTCUT); "
            "[pscustomobject]@{"
            "target=$item.TargetPath;"
            "arguments=$item.Arguments;"
            "working_directory=$item.WorkingDirectory;"
            "icon_location=$item.IconLocation"
            "} | ConvertTo-Json -Compress",
            CODEX_BALANCE_SHORTCUT=str(path),
        )
        if completed.returncode != 0:
            raise ShortcutError(
                completed.stderr.strip() or "无法读取 Windows 快捷方式"
            )
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise ShortcutError("Windows 快捷方式返回了无效数据") from exc
        if not isinstance(payload, dict):
            raise ShortcutError("Windows 快捷方式返回的数据格式无效")
        return ShortcutInfo(
            target=str(payload.get("target") or ""),
            arguments=str(payload.get("arguments") or ""),
            working_directory=str(payload.get("working_directory") or ""),
            icon_location=str(payload.get("icon_location") or ""),
        )

    def write(self, path: Path, info: ShortcutInfo) -> None:
        completed = self._run(
            "$shell = New-Object -ComObject WScript.Shell; "
            "$item = $shell.CreateShortcut($env:CODEX_BALANCE_SHORTCUT); "
            "$item.TargetPath = $env:CODEX_BALANCE_TARGET; "
            "$item.Arguments = $env:CODEX_BALANCE_ARGUMENTS; "
            "$item.WorkingDirectory = $env:CODEX_BALANCE_WORKING_DIRECTORY; "
            "$item.IconLocation = $env:CODEX_BALANCE_ICON; "
            "$item.Save()",
            CODEX_BALANCE_SHORTCUT=str(path),
            CODEX_BALANCE_TARGET=info.target,
            CODEX_BALANCE_ARGUMENTS=info.arguments,
            CODEX_BALANCE_WORKING_DIRECTORY=info.working_directory,
            CODEX_BALANCE_ICON=info.icon_location,
        )
        if completed.returncode != 0:
            raise ShortcutError(
                completed.stderr.strip() or "无法写入 Windows 快捷方式"
            )

    def _run_app_id(self, path: Path, action: str, app_id: str = "") -> str:
        script = r"""
$source = @'
using System;
using System.Runtime.InteropServices;

public static class CodexBalanceAppId
{
    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    public struct PropertyKey
    {
        public Guid FormatId;
        public uint PropertyId;
    }

    [StructLayout(LayoutKind.Explicit, Size = 24)]
    public struct PropVariant
    {
        [FieldOffset(0)]
        public ushort VariantType;
        [FieldOffset(8)]
        public IntPtr PointerValue;
    }

    [ComImport]
    [Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IPropertyStore
    {
        [PreserveSig] int GetCount(out uint count);
        [PreserveSig] int GetAt(uint index, out PropertyKey key);
        [PreserveSig] int GetValue(ref PropertyKey key, out PropVariant value);
        [PreserveSig] int SetValue(ref PropertyKey key, ref PropVariant value);
        [PreserveSig] int Commit();
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SHGetPropertyStoreFromParsingName(
        string path,
        IntPtr context,
        uint flags,
        ref Guid interfaceId,
        out IPropertyStore store);

    [DllImport("ole32.dll")]
    private static extern int PropVariantClear(ref PropVariant value);

    private static readonly PropertyKey AppIdKey = new PropertyKey
    {
        FormatId = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"),
        PropertyId = 5
    };

    private static IPropertyStore Open(string path)
    {
        Guid interfaceId = typeof(IPropertyStore).GUID;
        IPropertyStore store;
        int result = SHGetPropertyStoreFromParsingName(
            path,
            IntPtr.Zero,
            2,
            ref interfaceId,
            out store);
        if (result < 0)
        {
            Marshal.ThrowExceptionForHR(result);
        }
        return store;
    }

    public static void Set(string path, string appId)
    {
        IPropertyStore store = Open(path);
        IntPtr pointer = Marshal.StringToCoTaskMemUni(appId);
        PropVariant value = new PropVariant
        {
            VariantType = 31,
            PointerValue = pointer
        };
        try
        {
            PropertyKey key = AppIdKey;
            int result = store.SetValue(ref key, ref value);
            if (result < 0)
            {
                Marshal.ThrowExceptionForHR(result);
            }
            result = store.Commit();
            if (result < 0)
            {
                Marshal.ThrowExceptionForHR(result);
            }
        }
        finally
        {
            Marshal.FreeCoTaskMem(pointer);
            Marshal.ReleaseComObject(store);
        }
    }

    public static string Get(string path)
    {
        IPropertyStore store = Open(path);
        try
        {
            PropertyKey key = AppIdKey;
            PropVariant value;
            int result = store.GetValue(ref key, out value);
            if (result < 0)
            {
                Marshal.ThrowExceptionForHR(result);
            }
            try
            {
                return value.VariantType == 31
                    ? Marshal.PtrToStringUni(value.PointerValue) ?? ""
                    : "";
            }
            finally
            {
                PropVariantClear(ref value);
            }
        }
        finally
        {
            Marshal.ReleaseComObject(store);
        }
    }
}
'@
if (-not ("CodexBalanceAppId" -as [type])) {
    Add-Type -TypeDefinition $source
}
if ($env:CODEX_BALANCE_APPID_ACTION -eq "set") {
    [CodexBalanceAppId]::Set(
        $env:CODEX_BALANCE_SHORTCUT,
        $env:CODEX_BALANCE_APPID)
    Write-Output "ok"
} else {
    [CodexBalanceAppId]::Get($env:CODEX_BALANCE_SHORTCUT)
}
"""
        completed = self._run(
            script,
            CODEX_BALANCE_SHORTCUT=str(path),
            CODEX_BALANCE_APPID_ACTION=action,
            CODEX_BALANCE_APPID=app_id,
        )
        if completed.returncode != 0:
            raise ShortcutError(
                completed.stderr.strip()
                or "无法读写 Windows 快捷方式应用标识"
            )
        return completed.stdout.strip()

    def set_app_user_model_id(self, path: Path, app_id: str) -> None:
        shortcut = Path(path)
        if shortcut.suffix.casefold() != ".lnk" or not shortcut.is_file():
            raise ValueError("快捷方式必须是已存在的 .lnk 文件")
        self._run_app_id(shortcut, "set", app_id)

    def get_app_user_model_id(self, path: Path) -> str:
        shortcut = Path(path)
        if shortcut.suffix.casefold() != ".lnk" or not shortcut.is_file():
            raise ValueError("快捷方式必须是已存在的 .lnk 文件")
        return self._run_app_id(shortcut, "get")


def _fingerprint(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise ShortcutError(f"无法读取快捷方式：{exc}") from exc


class ShortcutService:
    def __init__(
        self,
        backup_dir: Path,
        backend: ShortcutBackend | None = None,
    ) -> None:
        self.backup_dir = Path(backup_dir)
        self.backend = backend or PowerShellShortcutBackend()

    def _validate_shortcut(self, path: Path) -> Path:
        path = Path(path)
        if path.suffix.casefold() != ".lnk" or not path.is_file():
            raise ValueError("快捷方式必须是已存在的 .lnk 文件")
        return path

    def inspect(self, path: Path) -> ShortcutInfo:
        return self.backend.inspect(self._validate_shortcut(path))

    def adopt(self, path: Path, wrapper_executable: Path) -> ShortcutAdoption:
        shortcut = self._validate_shortcut(path)
        wrapper = Path(wrapper_executable)
        if not wrapper.is_absolute() or not wrapper.is_file():
            raise ValueError("Codex Balance 转发程序不存在")

        original_info = self.backend.inspect(shortcut)
        original_fingerprint = _fingerprint(shortcut)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", shortcut.stem).strip("._")
        if not safe_name:
            safe_name = "shortcut"
        backup = (
            self.backup_dir
            / f"{safe_name}-{original_fingerprint[:12]}.lnk"
        )
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(shortcut, backup)
        wrapper_info = ShortcutInfo(
            target=str(wrapper),
            arguments="--launch-bound",
            working_directory=str(wrapper.parent),
            icon_location=original_info.icon_location,
        )
        try:
            self.backend.write(shortcut, wrapper_info)
            self.backend.set_app_user_model_id(
                shortcut,
                APP_USER_MODEL_ID,
            )
            adopted_fingerprint = _fingerprint(shortcut)
        except Exception:
            shutil.copy2(backup, shortcut)
            raise
        return ShortcutAdoption(
            shortcut_path=shortcut,
            backup_path=backup,
            original_fingerprint=original_fingerprint,
            adopted_fingerprint=adopted_fingerprint,
            original=original_info,
        )

    def restore(self, adoption: ShortcutAdoption) -> None:
        shortcut = self._validate_shortcut(adoption.shortcut_path)
        current_fingerprint = _fingerprint(shortcut)
        if current_fingerprint != adoption.adopted_fingerprint:
            raise ShortcutChangedError(
                f"快捷方式在接管后已被修改；原备份位于 {adoption.backup_path}"
            )
        if not adoption.backup_path.is_file():
            raise ShortcutError(f"快捷方式备份不存在：{adoption.backup_path}")
        shutil.copy2(adoption.backup_path, shortcut)
