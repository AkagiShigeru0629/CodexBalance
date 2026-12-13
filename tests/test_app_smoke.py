from pathlib import Path

from PySide6.QtCore import QObject, Signal

from codex_balance.app import CodexBalanceApplication
from codex_balance.controller import OverlaySession
from codex_balance.launcher_binding import LauncherBinding


class FakeController(QObject):
    terminated = Signal(str)
    quit_requested = Signal()

    def __init__(self):
        super().__init__()
        self.session = OverlaySession(
            "needs_restart",
            None,
            "Codex 未开启本机调试端口；未结束或重启 Codex。",
        )
        self.stop_count = 0
        self.connect_count = 0
        self.reattach_count = 0
        self.bound_binding = None

    def connect_or_launch(self, confirm_restart):
        self.connect_count += 1
        return self.session

    def connect_bound(self, binding):
        self.bound_binding = binding
        return self.session

    def reattach(self):
        self.reattach_count += 1
        return True

    def stop(self):
        self.stop_count += 1

    def status_text(self):
        return self.session.message


class FakeBindingStore:
    def __init__(self, binding=None):
        self.binding = binding
        self.saved = []
        self.clear_count = 0

    def load(self):
        return self.binding

    def save(self, binding):
        self.binding = binding
        self.saved.append(binding)

    def clear(self):
        self.binding = None
        self.clear_count += 1


class FakeShortcutService:
    def __init__(self, adoption=None, error=None):
        self.adoption = adoption
        self.error = error
        self.adopted = []
        self.restored = []

    def adopt(self, path, wrapper_executable):
        self.adopted.append((path, wrapper_executable))
        if self.error is not None:
            raise self.error
        return self.adoption

    def restore(self, adoption):
        self.restored.append(adoption)


def _app(
    qapp,
    *,
    tray=True,
    exit_on_quit=False,
    auto_attach=False,
    **overrides,
):
    return CodexBalanceApplication(
        controller=FakeController(),
        application=qapp,
        single_instance=False,
        show_tray=tray,
        exit_on_quit=exit_on_quit,
        auto_attach=auto_attach,
        **overrides,
    )


def test_app_starts_offscreen(qapp):
    app = _app(qapp, tray=False)

    app.start()

    assert app.application is qapp
    assert app.started is True
    assert app.main_window_created is False


def test_application_icon_uses_packaged_coin_asset():
    from codex_balance.app import _application_icon_path

    icon_path = _application_icon_path()

    assert icon_path.name == "icon.ico"
    assert icon_path.is_file()


def test_windows_app_user_model_id_is_set():
    from codex_balance.app import _set_windows_app_user_model_id

    assert _set_windows_app_user_model_id() is True


def test_windows_app_identity_registration_succeeds():
    import winreg

    from codex_balance.app import _register_windows_app_identity

    app_id = "CodexBalance.Overlay.Test"
    key_path = rf"Software\Classes\AppUserModelId\{app_id}"
    try:
        assert _register_windows_app_identity(app_id) is True
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            assert winreg.QueryValueEx(key, "DisplayName")[0] == "Codex Balance"
            assert winreg.QueryValueEx(key, "IconUri")[0].endswith("icon.ico")
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
        except FileNotFoundError:
            pass


def test_tray_menu_has_inject_and_quit(qapp):
    app = _app(qapp)
    app.start()

    labels = [action.text() for action in app.menu.actions()]

    assert "注入余额浮层" in labels
    assert "退出" in labels


def test_status_reports_no_debug_port(qapp):
    app = _app(qapp, tray=False)

    assert "未开启本机调试端口" in app.status_text()
    assert "未结束或重启 Codex" in app.status_text()


def test_app_quit_calls_controller_stop(qapp):
    app = _app(qapp, tray=False)
    controller = app.controller

    app.quit()

    assert controller.stop_count == 1


def test_controller_termination_exits_app(qapp):
    app = _app(qapp, tray=False, exit_on_quit=False)
    app.start()

    app.controller.terminated.emit("Codex 已退出")

    assert app.controller.stop_count == 1


def test_main_dispatches_session_start(monkeypatch):
    from codex_balance import app as app_module
    from codex_balance import hook_config, session_launch
    from codex_balance import __main__ as entry

    called = []
    monkeypatch.setattr(app_module, "main", lambda args: called.append(("app", args)) or 0)
    monkeypatch.setattr(session_launch, "run_session_start", lambda: called.append(("session",)) or 0)
    monkeypatch.setattr(hook_config, "install_hook", lambda *args: called.append(("install", args)) or True)
    monkeypatch.setattr(hook_config, "remove_hook", lambda *args: called.append(("remove", args)) or True)

    assert entry.main(["CodexBalance.exe", "--session-start"]) == 0
    assert called == [("session",)]


def test_main_dispatches_launch_bound_directly(monkeypatch):
    from codex_balance import app as app_module
    from codex_balance import __main__ as entry

    called = []
    monkeypatch.setattr(
        app_module,
        "main",
        lambda args, bound_start=False: (
            called.append((args, bound_start)) or 0
        ),
    )

    assert entry.main(
        ["CodexBalance.exe", "--launch-bound", "--other-argument"]
    ) == 0

    assert called == [
        (["CodexBalance.exe", "--other-argument"], True)
    ]


def test_main_dispatches_binding_command_without_starting_app(monkeypatch):
    from codex_balance import binding_cli
    from codex_balance import app as app_module
    from codex_balance import __main__ as entry

    called = []
    monkeypatch.setattr(
        binding_cli,
        "run_binding_command",
        lambda args, wrapper_executable: called.append(
            (args, wrapper_executable)
        ) or 0,
    )
    monkeypatch.setattr(
        app_module,
        "main",
        lambda *args, **kwargs: called.append(("app", args, kwargs)) or 1,
    )

    assert entry.main(["CodexBalance.exe", "--bind-official"]) == 0
    assert called[0][0] == ["CodexBalance.exe", "--bind-official"]
    assert all(item[0] != "app" for item in called)


def test_main_dispatches_install_hook(monkeypatch, tmp_path):
    from codex_balance import app as app_module
    from codex_balance import hook_config
    from codex_balance import __main__ as entry

    called = []
    monkeypatch.setattr(app_module, "main", lambda args: called.append(("app", args)) or 0)
    monkeypatch.setattr(hook_config, "install_hook", lambda *args: called.append(args) or True)

    assert entry.main(["CodexBalance.exe", "--install-codex-hook"]) == 0
    assert called and called[0][0] == Path.home() / ".codex" / "hooks.json"


def test_main_dispatches_remove_hook(monkeypatch):
    from codex_balance import app as app_module
    from codex_balance import hook_config
    from codex_balance import __main__ as entry

    called = []
    monkeypatch.setattr(app_module, "main", lambda args: called.append(("app", args)) or 0)
    monkeypatch.setattr(hook_config, "remove_hook", lambda *args: called.append(args) or True)

    assert entry.main(["CodexBalance.exe", "--remove-codex-hook"]) == 0
    assert called and called[0][0] == Path.home() / ".codex" / "hooks.json"


def test_main_uses_codex_home_for_hook_path(monkeypatch, tmp_path):
    from codex_balance import hook_config
    from codex_balance import __main__ as entry

    called = []
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(hook_config, "install_hook", lambda *args: called.append(args) or True)

    assert entry.main(["CodexBalance.exe", "--install-codex-hook"]) == 0
    assert called[0][0] == tmp_path / "hooks.json"


def test_controller_quit_request_quits_app(qapp):
    app = _app(qapp, tray=False, exit_on_quit=False)
    app.start()

    app.controller.quit_requested.emit()

    assert app.controller.stop_count == 1


def test_bound_start_connects_saved_binding_before_tray_attach(qtbot, qapp):
    binding = LauncherBinding(kind="official")
    store = FakeBindingStore(binding)
    app = _app(
        qapp,
        auto_attach=True,
        bound_start=True,
        binding_store=store,
    )

    app.start()

    qtbot.waitUntil(lambda: app.controller.bound_binding == binding, timeout=1000)
    assert app.controller.connect_count == 0


def test_normal_start_uses_existing_auto_attach_path(qtbot, qapp):
    app = _app(
        qapp,
        auto_attach=True,
        bound_start=False,
    )
    calls = []
    app._auto_attach_now = lambda: calls.append("auto")
    app._bound_attach_now = lambda: calls.append("bound")

    app.start()

    qtbot.waitUntil(lambda: bool(calls), timeout=1000)
    assert calls == ["auto"]


def test_bound_start_writes_runtime_log(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    binding = LauncherBinding(kind="official")
    store = FakeBindingStore(binding)
    app = _app(
        qapp,
        tray=False,
        bound_start=True,
        binding_store=store,
    )
    app.controller.session = OverlaySession(
        "error",
        None,
        "启动器未提供调试端口",
    )
    app._show_warning = lambda title, message: None

    app._bound_attach_now()

    log_path = tmp_path / "CodexBalance" / "logs" / "runtime.log"
    text = log_path.read_text(encoding="utf-8")
    assert "bound_start kind=official" in text
    assert "connect_finished mode=error" in text


def test_bound_start_shows_one_error_dialog(qapp):
    binding = LauncherBinding(kind="official")
    store = FakeBindingStore(binding)
    app = _app(
        qapp,
        tray=False,
        bound_start=True,
        binding_store=store,
    )
    app.controller.session = OverlaySession(
        "error",
        None,
        "无法启动第三方启动器：拒绝访问",
    )
    messages = []
    app._show_warning = lambda title, message: messages.append(
        (title, message)
    )

    app._bound_attach_now()

    assert messages == [
        ("Codex Balance", "无法启动第三方启动器：拒绝访问")
    ]


def test_missing_binding_does_not_connect_or_require_gui_wizard(qapp):
    store = FakeBindingStore()
    app = _app(
        qapp,
        binding_store=store,
    )
    messages = []
    app._show_warning = lambda title, message: messages.append(
        (title, message)
    )

    app._bound_attach_now()

    assert app.controller.bound_binding is None
    assert messages == []


def test_restore_shortcut_action_restores_and_clears_binding(qapp, tmp_path):
    binding = LauncherBinding(
        kind="launcher",
        launcher_path=r"D:\工具 目录\GloryCodexBoot.exe",
        working_directory=r"D:\工具 目录",
        shortcut_path=str(tmp_path / "Codex 荣耀启动.lnk"),
        shortcut_backup_path=str(tmp_path / "backup.lnk"),
        shortcut_fingerprint="adopted",
    )
    store = FakeBindingStore(binding)
    shortcuts = FakeShortcutService()
    app = _app(
        qapp,
        binding_store=store,
        shortcut_service=shortcuts,
    )

    app._restore_shortcut()

    assert len(shortcuts.restored) == 1
    assert shortcuts.restored[0].shortcut_path == Path(binding.shortcut_path)
    assert shortcuts.restored[0].backup_path == Path(binding.shortcut_backup_path)
    assert shortcuts.restored[0].adopted_fingerprint == "adopted"
    assert store.clear_count == 1
