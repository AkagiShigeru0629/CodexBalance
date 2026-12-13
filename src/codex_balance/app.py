from __future__ import annotations

import ctypes
import logging
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .controller import OverlayController, OverlaySession
from .launcher_binding import BindingStore
from .runtime_logging import configure_runtime_logging
from .shortcuts import (
    APP_USER_MODEL_ID,
    ShortcutAdoption,
    ShortcutChangedError,
    ShortcutInfo,
    ShortcutService,
)


def _application_icon_path() -> Path:
    return Path(__file__).with_name("resources") / "icon.ico"


def _tray_icon() -> QIcon:
    return QIcon(str(_application_icon_path()))


def _register_windows_app_identity(
    app_id: str = APP_USER_MODEL_ID,
) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    key_path = rf"Software\Classes\AppUserModelId\{app_id}"
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(
                key,
                "DisplayName",
                0,
                winreg.REG_SZ,
                "Codex Balance",
            )
            winreg.SetValueEx(
                key,
                "IconUri",
                0,
                winreg.REG_SZ,
                str(_application_icon_path()),
            )
            winreg.SetValueEx(
                key,
                "RelaunchCommand",
                0,
                winreg.REG_SZ,
                f'"{sys.executable}"',
            )
        return True
    except OSError:
        return False


def _set_windows_app_user_model_id() -> bool:
    if sys.platform != "win32":
        return False
    _register_windows_app_identity()
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        set_app_id = shell32.SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = [ctypes.c_wchar_p]
        set_app_id.restype = ctypes.c_long
        return int(set_app_id(APP_USER_MODEL_ID)) >= 0
    except (AttributeError, OSError):
        return False


def _apply_application_icon(application: QApplication) -> None:
    icon = _tray_icon()
    if not icon.isNull():
        application.setWindowIcon(icon)


class CodexBalanceApplication(QObject):
    def __init__(
        self,
        *,
        controller: OverlayController | None = None,
        application: QApplication | None = None,
        single_instance: bool = True,
        show_tray: bool = True,
        exit_on_quit: bool = True,
        auto_attach: bool = True,
        bound_start: bool = False,
        binding_store: BindingStore | None = None,
        shortcut_service: ShortcutService | None = None,
        argv: list[str] | None = None,
    ) -> None:
        super().__init__()
        existing = QApplication.instance()
        if application is not None:
            self.application = application
        elif existing is not None:
            self.application = existing
        else:
            self.application = QApplication(argv or sys.argv)
        self.controller = controller or OverlayController()
        terminated = getattr(self.controller, "terminated", None)
        if terminated is not None:
            terminated.connect(self._on_controller_terminated)
        quit_requested = getattr(self.controller, "quit_requested", None)
        if quit_requested is not None:
            quit_requested.connect(self.quit)
        self.show_tray = show_tray
        self.exit_on_quit = exit_on_quit
        self._auto_attach = auto_attach
        self.bound_start = bound_start
        local_app_data = Path(
            os.environ.get("LOCALAPPDATA")
            or (Path.home() / "AppData" / "Local")
        )
        app_data = local_app_data / "CodexBalance"
        self._runtime_log_path = configure_runtime_logging(app_data)
        self._logger = logging.getLogger("codex_balance.app")
        self._binding_store = binding_store or BindingStore(
            app_data / "launcher-binding.json"
        )
        self._shortcut_service = shortcut_service or ShortcutService(
            app_data / "shortcuts"
        )
        self.started = False
        self.main_window_created = False
        self.menu: QMenu | None = None
        self.tray: QSystemTrayIcon | None = None
        self._actions: list[QAction] = []
        self._quit_done = False

        self._lock: QLockFile | None = None
        self.single_instance_ok = True
        if single_instance:
            lock_path = Path(tempfile.gettempdir()) / "CodexBalance.lock"
            self._lock = QLockFile(str(lock_path))
            self._lock.setStaleLockTime(0)
            self.single_instance_ok = self._lock.tryLock(100)

    def start(self) -> bool:
        if not self.single_instance_ok:
            return False
        if self.started:
            return True
        self.started = True
        if self.show_tray:
            self._build_tray()
        if self._auto_attach:
            attach_now = (
                self._bound_attach_now
                if self.bound_start
                else self._auto_attach_now
            )
            QTimer.singleShot(0, attach_now)
        return True

    def _build_tray(self) -> None:
        menu = QMenu()
        inject = QAction("注入余额浮层", menu)
        reconnect = QAction("重新连接", menu)
        restore = QAction("恢复原快捷方式", menu)
        quit_action = QAction("退出", menu)
        inject.triggered.connect(self.inject)
        reconnect.triggered.connect(self.inject)
        restore.triggered.connect(self._restore_shortcut)
        quit_action.triggered.connect(self.quit)
        menu.addAction(inject)
        menu.addAction(reconnect)
        menu.addSeparator()
        menu.addAction(restore)
        menu.addSeparator()
        menu.addAction(quit_action)
        self._actions = [inject, reconnect, restore, quit_action]
        self.menu = menu

        tray = QSystemTrayIcon(_tray_icon(), self)
        tray.setToolTip(self.status_text())
        tray.setContextMenu(menu)
        self.tray = tray
        if QSystemTrayIcon.isSystemTrayAvailable():
            tray.show()

    def _confirm_restart(self, message: str) -> bool:
        result = QMessageBox.question(
            None,
            "Codex Balance",
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return result == QMessageBox.StandardButton.Yes

    def _auto_attach_now(self) -> None:
        if self.controller.session is None:
            self._connect()

    def _bound_attach_now(self) -> None:
        if (
            self.controller.session is not None
            and self.controller.session.mode in {"attached", "launched"}
        ):
            return
        binding = self._binding_store.load()
        if binding is None:
            self._logger.info("bound_start missing_binding")
            if self.tray is not None:
                self.tray.setToolTip(
                    "Codex Balance\n未绑定启动器；"
                    "请通过 Codex 对话完成绑定"
                )
            return
        self._logger.info("bound_start kind=%s", binding.kind)
        if self.tray is not None:
            self.tray.showMessage(
                "Codex Balance",
                "正在启动 Codex",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )
        session = self.controller.connect_bound(binding)
        self._logger.info(
            "connect_finished mode=%s message=%s",
            session.mode,
            session.message,
        )
        self._update_status(session)
        if session.mode == "error":
            self._report_bound_error(session.message)

    def _report_bound_error(self, message: str) -> None:
        self._logger.error("bound_start_failed message=%s", message)
        self._show_warning("Codex Balance", message)

    def _restore_shortcut(self) -> None:
        binding = self._binding_store.load()
        if (
            binding is None
            or not binding.shortcut_path
            or not binding.shortcut_backup_path
            or not binding.shortcut_fingerprint
        ):
            self._show_warning("恢复快捷方式", "没有可恢复的已接管快捷方式。")
            return
        adoption = ShortcutAdoption(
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
        try:
            self._shortcut_service.restore(adoption)
        except ShortcutChangedError as exc:
            self._show_warning("快捷方式已被修改", str(exc))
            return
        except Exception as exc:
            self._show_warning("恢复快捷方式失败", str(exc))
            return
        self._binding_store.clear()

    def _show_warning(self, title: str, message: str) -> None:
        QMessageBox.warning(None, title, message)

    def _connect(self) -> OverlaySession:
        session = self.controller.connect_or_launch(self._confirm_restart)
        self._update_status(session)
        return session

    def inject(self) -> None:
        session = self.controller.session
        if session is not None and session.mode in {"attached", "launched"}:
            if self.controller.reattach():
                self._update_status(self.controller.session)
                return
        self._bound_attach_now()

    def _update_status(self, session: OverlaySession | None) -> None:
        if self.tray is not None:
            text = session.message if session else self.status_text()
            self.tray.setToolTip(f"Codex Balance\n{text}")

    def _on_controller_terminated(self, message: str) -> None:
        if self.tray is not None:
            self.tray.setToolTip(f"Codex Balance\n{message}")
        self.quit()

    def status_text(self) -> str:
        session = self.controller.session
        if session is None:
            return "Codex Balance：尚未连接 Codex"
        mode = {
            "attached": "已附着",
            "launched": "已启动",
            "needs_restart": "需要处理",
            "error": "发生错误",
        }.get(session.mode, session.mode)
        return f"{mode}：{session.message}"

    def quit(self) -> None:
        if self._quit_done:
            return
        self._quit_done = True
        self.controller.stop()
        if self.tray is not None:
            self.tray.hide()
        if self.exit_on_quit:
            self.application.quit()


def main(
    argv: list[str] | None = None,
    *,
    bound_start: bool = False,
) -> int:
    args = list(argv if argv is not None else sys.argv)
    _set_windows_app_user_model_id()
    if "--smoke-test" in args:
        application = QApplication(args)
        _apply_application_icon(application)
        QTimer.singleShot(0, application.quit)
        return int(application.exec())

    application = QApplication(args)
    _apply_application_icon(application)
    balance_app = CodexBalanceApplication(
        application=application,
        argv=args,
        auto_attach=True,
        bound_start=bound_start,
    )
    if not balance_app.start():
        return 1
    application.aboutToQuit.connect(balance_app.quit)
    return int(application.exec())
