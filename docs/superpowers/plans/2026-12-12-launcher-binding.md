# Codex Launcher Binding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users keep their preferred Codex launcher, start that launcher first, then attach the balance monitor after Codex exposes its local debugging port.

**Architecture:** A small binding module persists the selected launcher and safely adopts a Windows shortcut. A launch service starts either official Codex or the saved third-party target, waits for the Codex debugging endpoint, and hands the running process to the existing overlay controller. First-run UI and tray actions configure, replace, and restore the binding.

**Tech Stack:** Python 3.11+, PySide6, psutil, Windows PowerShell shortcut COM, pytest, pytest-qt, PyInstaller.

**Spec:** `docs/superpowers/specs/2026-12-12-launcher-binding-design.md`

> **Revision 2026-12-12:** User review rejected the first-run GUI binding wizard.
> Binding choices must be asked by Codex in the installation conversation, then
> applied through the no-interface commands implemented in `binding_cli.py`.
> Task 5's wizard-specific steps are superseded by that revision.

## Global Constraints

- Codex Balance must first start the selected launcher and only then attach the overlay.
- Official Codex is discovered automatically; any other launcher must be selected as `.exe` or `.lnk`.
- A third-party launcher must ultimately expose a `127.0.0.1` remote debugging port.
- Never terminate Codex without explicit user confirmation.
- Persist only local launcher paths and shortcut metadata in `%LOCALAPPDATA%\CodexBalance\launcher-binding.json`.
- Back up only the adopted `.lnk`; do not copy the launcher, Codex, user data, or private configuration.
- Do not overwrite a shortcut that the user changed after adoption.
- No Windows startup registration and no background watchdog before the user clicks an adopted shortcut.
- Do not commit or push without explicit user approval. The repository currently has no approved baseline commit and all files appear untracked.

## Review Focus

- Shortcut paths containing spaces, Chinese characters, or quoted arguments must resolve without dropping arguments.
- Restoring an adopted shortcut must fail safely if the shortcut changed after adoption.
- A third-party launcher exiting before Codex is ready must not be treated as success.
- Existing Codex without a debugging port must produce an error and remain running.
- Missing or corrupt binding files must reopen setup and must not execute untrusted data.

---

### Task 1: Binding Model and Store

**Files:**
- Create: `src/codex_balance/launcher_binding.py`
- Create: `tests/test_launcher_binding.py`

**Interfaces:**
- Consumes: standard library only.
- Produces: `BindingKind = Literal["official", "launcher"]`
- Produces: `LauncherBinding(kind, launcher_path=None, arguments="", working_directory=None, shortcut_path=None, shortcut_backup_path=None, shortcut_fingerprint=None)`
- Produces: `BindingError(RuntimeError)`
- Produces: `BindingStore(path: Path).load() -> LauncherBinding | None`
- Produces: `BindingStore.save(binding: LauncherBinding) -> None`
- Produces: `BindingStore.clear() -> None`

- [ ] **Step 1: Write failing binding-store tests**

Add tests named `test_binding_store_round_trips_official_binding`, `test_binding_store_round_trips_launcher_binding`, `test_binding_store_rejects_missing_launcher_file`, `test_binding_store_returns_none_for_corrupt_json`, and `test_binding_store_clear_removes_file`.

The launcher round-trip fixture must use a real temporary `.exe` file and these exact values:

```python
LauncherBinding(
    kind="launcher",
    launcher_path=r"D:\工具 目录\GloryCodexBoot.exe",
    arguments="--profile 荣耀",
    working_directory=r"D:\工具 目录",
    shortcut_path=r"C:\Users\User\Desktop\Codex 荣耀启动.lnk",
    shortcut_backup_path=r"C:\Users\User\AppData\Local\CodexBalance\shortcuts\abc.lnk",
    shortcut_fingerprint="abc123",
)
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_launcher_binding.py -v`

Expected: collection fails because `codex_balance.launcher_binding` does not exist.

- [ ] **Step 3: Implement the binding dataclass and atomic JSON store**

Write schema version `1`. Validate that `kind` is one of the literal values, that a third-party `launcher_path` exists and is a file, and that official bindings do not require a launcher path. Return `None` from `load()` for missing, corrupt, unknown-version, or invalid-path data. Write via a sibling `.tmp` file and `Path.replace()`.

- [ ] **Step 4: Run the focused and full tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_launcher_binding.py -v`

Expected: all focused tests pass.

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: existing tests and the new binding tests pass.

---

### Task 2: Shortcut Inspection, Adoption, and Safe Restore

**Files:**
- Create: `src/codex_balance/shortcuts.py`
- Create: `tests/test_shortcuts.py`

**Interfaces:**
- Consumes: `LauncherBinding` fields from Task 1.
- Produces: `ShortcutInfo(target, arguments, working_directory, icon_location)`
- Produces: `ShortcutAdoption(shortcut_path, backup_path, original_fingerprint)`
- Produces: `ShortcutChangedError(RuntimeError)`
- Produces: `ShortcutService(backup_dir: Path, backend: ShortcutBackend | None = None)`
- Produces: `ShortcutService.inspect(path: Path) -> ShortcutInfo`
- Produces: `ShortcutService.adopt(path: Path, wrapper_executable: Path) -> ShortcutAdoption`
- Produces: `ShortcutService.restore(adoption: ShortcutAdoption) -> None`

The backend protocol has `inspect(path) -> ShortcutInfo` and `write(path, info) -> None`. The production backend uses `WScript.Shell` through PowerShell and JSON; tests inject a fake backend.

- [ ] **Step 1: Write failing shortcut tests**

Add tests named `test_adopt_shortcut_backs_up_bytes_and_writes_wrapper`, `test_adopt_preserves_icon_and_arguments`, `test_restore_shortcut_restores_backup`, and `test_restore_refuses_shortcut_changed_after_adoption`.

The adoption assertion must require the wrapper command to be:

```python
target = str(wrapper_executable)
arguments = "--launch-bound"
```

- [ ] **Step 2: Run the shortcut tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_shortcuts.py -v`

Expected: collection fails because `codex_balance.shortcuts` does not exist.

- [ ] **Step 3: Implement shortcut fingerprinting and lifecycle**

Use SHA-256 of the shortcut file bytes as the fingerprint. Store backups under the injected backup directory using a sanitized filename plus fingerprint. Copy with `shutil.copy2`. Compare the current fingerprint before restore and raise `ShortcutChangedError` on mismatch.

- [ ] **Step 4: Implement the production Windows shortcut backend**

Resolve `.lnk` values through `WScript.Shell.CreateShortcut`. Preserve the original icon and working directory when writing the wrapper target `CodexBalance.exe --launch-bound`. Reject paths that are not existing `.lnk` files. Do not write user paths into the PowerShell command as raw source; pass them through environment variables and parse JSON output.

- [ ] **Step 5: Run focused and full tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_shortcuts.py -v`

Expected: all shortcut tests pass.

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

---

### Task 3: Launcher-First Start and Wait Service

**Files:**
- Create: `src/codex_balance/launcher.py`
- Create: `tests/test_launcher.py`

**Interfaces:**
- Consumes: `LauncherBinding` from Task 1.
- Consumes: `CodexPackage`, `RunningCodex`, `activate_codex`, `discover_codex_packages`, `find_running_codex`, and `select_codex_package` from `runtime.py`.
- Produces: `LauncherStartError(RuntimeError)`
- Produces: `DebugPortTimeoutError(LauncherStartError)`
- Produces: `BoundLauncher(..., timeout_seconds=30.0, poll_seconds=0.5).launch(binding: LauncherBinding) -> RunningCodex`

- [ ] **Step 1: Write failing launcher-order tests**

Add tests named `test_official_binding_activates_codex_with_allocated_loopback_port`, `test_third_party_binding_uses_saved_target_arguments_and_working_directory`, `test_waits_for_new_debug_port_when_launcher_exits`, `test_times_out_without_debug_port`, and `test_returns_existing_debug_codex_after_launcher_starts`.

Use fake `activator`, `process_source`, `popen_factory`, `sleep`, and monotonic clock functions. Assert that the launcher action occurs before the first debug-port polling call.

- [ ] **Step 2: Run the tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_launcher.py -v`

Expected: collection fails because `codex_balance.launcher` does not exist.

- [ ] **Step 3: Implement official launch and wait**

Select the highest installed Codex package, allocate one loopback port, call `activate_codex(package, port)`, and wait until a main Codex process exposes that port. Do not fall back to another port that belonged to a process present before activation.

- [ ] **Step 4: Implement third-party launch and wait**

Use the saved target as the executable, preserve its argument string and working directory, and start it detached with no console window. Poll the process source until a main Codex process exposes a loopback debugging port. Do not require the third-party launcher process to remain alive.

- [ ] **Step 5: Implement bounded, typed failures**

Raise `DebugPortTimeoutError` after 30 seconds with the launcher path in the message. Raise `LauncherStartError` for missing executables, package discovery failure, or process-start exceptions.

- [ ] **Step 6: Run focused and full tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_launcher.py -v`

Expected: all launcher tests pass.

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

---

### Task 4: Connect the Existing Controller to a Bound Launcher

**Files:**
- Modify: `src/codex_balance/controller.py`
- Modify: `tests/test_controller.py`

**Interfaces:**
- Consumes: `BoundLauncher.launch(binding) -> RunningCodex` from Task 3.
- Produces: `OverlayController.connect_bound(binding: LauncherBinding) -> OverlaySession`

- [ ] **Step 1: Write failing controller tests**

Add tests named `test_connect_bound_starts_launcher_before_starting_overlay`, `test_connect_bound_attaches_to_returned_debug_port`, and `test_connect_bound_reports_no_debug_port_without_restart_prompt`.

Inject a fake bound launcher returning `RunningCodex(pid=321, executable=r"C:\Apps\Codex\Codex.exe", debug_port=9222)`. Assert `_page_discoverer` receives `9222`, the bridge is created only after the launcher returns, and no confirmation callback is called.

- [ ] **Step 2: Run the failing controller tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_controller.py -k connect_bound -v`

Expected: FAIL because `connect_bound` does not exist.

- [ ] **Step 3: Implement `connect_bound` without changing legacy behavior**

Call `stop()`, reset `_stopping`, invoke the bound launcher, then call `_start_on_port(debug_port, "attached", "已启动所选启动器并附着余额监控")`. Catch `DebugPortTimeoutError` and `LauncherStartError`, returning `OverlaySession("error", None, str(exc))`. Leave `connect_or_launch` intact for explicit manual recovery.

- [ ] **Step 4: Run controller and full tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_controller.py -v`

Expected: all controller tests pass, including existing restart and reattach tests.

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

---

### Task 5: First-Run Binding, Internal Entry, and Tray Recovery Actions

**Files:**
- Create: `src/codex_balance/onboarding.py`
- Modify: `src/codex_balance/app.py`
- Modify: `src/codex_balance/__main__.py`
- Modify: `tests/test_app_smoke.py`
- Create: `tests/test_onboarding.py`

**Interfaces:**
- Consumes: `BindingStore`, `LauncherBinding`, `ShortcutService`, and `OverlayController.connect_bound`.
- Produces: `BindingSelection(binding, shortcut_to_adopt=None)`
- Produces: `QtBindingWizard.choose(parent=None) -> BindingSelection | None`
- Produces: `CodexBalanceApplication(..., binding_store=None, shortcut_service=None, binding_wizard=None, bound_start=False)`

- [ ] **Step 1: Write failing onboarding tests**

Add tests named `test_wizard_official_choice_returns_official_binding`, `test_wizard_launcher_choice_rejects_non_executable_paths`, `test_wizard_lnk_choice_returns_resolved_target_and_adoption`, and `test_wizard_cancel_returns_none`.

Inject file and choice callbacks into the wizard so tests do not open native dialogs.

- [ ] **Step 2: Write failing app-flow tests**

Add tests named `test_bound_start_connects_saved_binding_before_tray_attach`, `test_missing_binding_runs_wizard_before_connecting`, `test_adopted_shortcut_is_created_during_binding`, `test_restore_tray_action_calls_shortcut_restore`, and `test_quit_after_bound_connection_stops_controller`.

Use fake controller, binding store, shortcut service, and wizard. Assert the controller receives the saved binding exactly once.

- [ ] **Step 3: Run failing UI-flow tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_onboarding.py tests/test_app_smoke.py -v`

Expected: FAIL because the new wizard and app options do not exist.

- [ ] **Step 4: Implement the Qt binding wizard**

Use one question dialog for “官方 Codex” versus “其他启动器”. Official mode calls `discover_codex_packages()` and selects the highest version. Other mode opens a file chooser filtered to `.exe` and `.lnk`; `.lnk` is inspected and offered for adoption. Show the resolved target, arguments, and working directory before saving. Cancel saves nothing.

- [ ] **Step 5: Implement `--launch-bound` dispatch**

In `__main__.py`, remove `--launch-bound` from Qt arguments and call `app_main(clean_args, bound_start=True)`. In bound mode, load the binding, run the wizard only if invalid, call `controller.connect_bound(binding)`, and keep the tray process alive while the overlay is connected.

- [ ] **Step 6: Add tray actions**

Add “重新选择启动器…” and “恢复原快捷方式”. Rebinding saves the replacement before adopting the new shortcut. Restore calls `ShortcutService.restore`; if `ShortcutChangedError` occurs, show a warning containing the backup path and leave the current shortcut untouched.

- [ ] **Step 7: Run UI-flow, smoke, and full tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_onboarding.py tests/test_app_smoke.py -v`

Expected: all focused tests pass.

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

---

### Task 6: Documentation, Packaging, and Real Launcher Acceptance

**Files:**
- Modify: `README.md`
- Verify: `packaging/codex_balance.spec`
- Verify: `scripts/build.ps1`

**Interfaces:**
- Consumes: all previous tasks.
- Produces: documented binding, restoration, compatibility limits, and packaged `CodexBalance.exe`.

- [ ] **Step 1: Update README**

Document first-run binding, official discovery, `.exe`/`.lnk` support, launcher-first order, debug-port requirement, shortcut backup location, restore action, and the fact that the program never copies or modifies third-party launchers.

- [ ] **Step 2: Run source verification**

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

Run: `.\.venv\Scripts\python.exe -m compileall -q src`

Expected: exit code 0.

- [ ] **Step 3: Build the packaged application**

Run: `.\scripts\build.ps1`

Expected: tests pass, `dist\CodexBalance\CodexBalance.exe` exists, the offscreen smoke test exits 0, and `dist\CodexBalance-win-x64.zip` is created.

- [ ] **Step 4: Capture the binding wizard visual**

Run the packaged application with a temporary binding directory and use Qt offscreen capture or normal window capture to save a PNG under a task-local temporary directory. Inspect the image for readable Chinese text, no clipped buttons, and a clear official/other choice. Delete the temporary capture only after reporting its path.

- [ ] **Step 5: Perform real acceptance with Codex 荣耀启动**

Before changing the user's shortcut, print and confirm these exact targets:

```text
Shortcut: C:\Users\75664\Desktop\Codex 荣耀启动.lnk
Target: D:\codex项目\codex开屏\dist\GloryCodexBoot\GloryCodexBoot.exe
Arguments: (empty)
```

With explicit approval for the shortcut modification:

1. Back up and adopt the shortcut.
2. Close the current Codex process only after a separate confirmation.
3. Click the adopted “Codex 荣耀启动” shortcut.
4. Verify the Glory launcher appears before the balance overlay.
5. Verify the overlay attaches after Codex exposes its debugging page.
6. Quit Codex Balance and verify it does not reattach within the same Codex lifecycle.
7. Restore the shortcut and verify it again launches `GloryCodexBoot.exe`.

- [ ] **Step 6: Final repository review**

Run: `git status --short`

Run: `git diff --check`

Expected: no whitespace errors; list all changed files and any remaining untracked files. Do not commit or push without renewed user approval.

## 2026-12-12 绑定启动可靠性修复记录

- 第三方启动器改为通过 Windows Shell 打开，与资源管理器双击共用 ShellExecute 路径。
- 新增 `%LOCALAPPDATA%\CodexBalance\logs\runtime.log`，记录绑定启动、启动器请求、Shell 启动结果和最终连接状态。
- 绑定启动开始后显示“正在启动 Codex”；最终进入错误状态时显示一次明确错误对话框。
- 修改文件：`src/codex_balance/launcher.py`、`src/codex_balance/app.py`、`src/codex_balance/runtime_logging.py`、`tests/test_launcher.py`、`tests/test_app_smoke.py`、`README.md`。
- 全量测试：159 passed。
- 编译检查：`python -m compileall -q src` 退出码 0。
- WinError 17、18 兼容修复此前已覆盖。
- 发布构建：`scripts/build.ps1` 成功；`dist\CodexBalance\CodexBalance.exe` 离屏冒烟通过；`dist\CodexBalance-win-x64.zip` 已生成。
- 打包集成验证：使用隔离配置确认打包 EXE 能通过 Windows Shell 启动测试目标，并写入 `bound_start`、`launcher_request`、`shell_launch_accepted` 日志。
- 最终独立审查发现普通启动与钩子启动误走绑定路径；已补回归测试并修复 `bound_start` 分流，最终发布包已重新构建。
- 未验证：真实冷启动仍需要完全退出当前 Codex 后点击已接管的“Codex 荣耀启动”；本次未结束正在使用的 Codex。

## 2026-12-13 延迟页面注入修复记录

- 问题：Codex 调试端口已出现，但主页面通常还要约 5 秒才创建；原实现只等待约 4.2 秒，过早提示“未找到唯一的 Codex 主页面”。
- 修复：页面发现改为条件等待，最多等待 15 秒；页面出现后立即注入，不再固定只尝试 12 次。
- 修改文件：`src/codex_balance/controller.py`、`tests/test_controller.py`。
- 定向测试：页面第 12.5 秒就绪时成功附着，`test_controller.py` 21 passed。
- 全量测试：160 passed；编译检查退出码 0；发布包已重新构建。
- 真实验证：最新 EXE 附着当前 Codex 的 `127.0.0.1:9833` 调试端口，确认主页面存在 `codex-balance-overlay-root`。

## 2026-12-13 浮层越界位置修复记录

- 问题：保存的浮层坐标来自较宽视口，窗口缩窄后仍恢复到旧位置；节点成功注入但可能位于可视区域外。
- 修复：保存位置和拖动位置统一限制在当前视口内，窗口尺寸变化时重新校正。
- 修改文件：`src/codex_balance/resources/overlay.js`、`tests/test_payload.py`。
- 定向测试：浮层 JavaScript 29 passed。
- 全量测试：161 passed；编译检查退出码 0；发布包已重新构建。
- 真实验证：当前视口 `1280×805` 中浮层位于 `left=998/right=1224/top=90`，中心命中元素为 `codex-balance-overlay-root`。

## 2026-12-13 CodexBalance 蓝色钱币图标修复记录

- 问题：任务管理器中的 `CodexBalance.exe` 显示荣耀启动器的金色徽章。
- 修复：重绘蓝色钱币 ICO，包含 16、20、24、32、40、48、64、128、256 像素尺寸；不再依赖字体字形。
- 蓝色钱币用于 CodexBalance 的 EXE、应用窗口和托盘；接管快捷方式继续保留用户原启动器图标，两者不建立视觉绑定。
- 设置独立 Windows AppUserModelID，使 CodexBalance 的进程图标归属保持独立。
- 修改文件：`scripts/create-icon.py`、`src/codex_balance/resources/icon.ico`、`src/codex_balance/app.py`、`tests/test_icon.py`、`tests/test_app_smoke.py`、`tests/test_shortcuts.py`。
- 当前“Codex 荣耀启动”快捷方式已恢复原荣耀图标，同时保留指向 CodexBalance 的目标和 `--launch-bound` 参数；快捷方式指纹恢复为 `4C6A0F065026E0D227FAEDB0BDD6A94F08C157F9AA9AADA43C189AD08F8D5463`。
- 全量测试：163 passed；编译检查退出码 0；发布包已重新构建。

## 2026-12-13 Codex 退出自动关闭记录

- 问题：健康检查触发容错重连时始终保留后台进程；即使 Codex 主进程已经消失，用户仍需从任务管理器结束 CodexBalance。
- 修复：重连失败后核对 Codex 主进程；进程已消失时清理余额服务和调试连接，并发出退出信号。Codex 仅短暂无响应时仍保留自动重试。
- 断开后会先检查 Codex 主进程；确认已退出时立即结束，不等待页面重连超时。
- 修改文件：`src/codex_balance/controller.py`、`tests/test_controller.py`。
- 定向测试：`test_health_reattach_exits_when_codex_process_is_gone` 通过，控制器测试 22 passed。
- 全量测试：164 passed；编译检查退出码 0；发布包已重新构建。

## 2026-12-13 进程图标与应用标识复核

- 修复 `SetCurrentProcessExplicitAppUserModelID` 未检查返回值的问题，改为显式设置参数类型并验证 HRESULT。
- 确认资源管理器视角和构建目录使用同一个 EXE 哈希；EXE 内嵌图标为蓝色钱币。
- 确认“Codex 荣耀启动”快捷方式仍保持原荣耀图标，不与 CodexBalance 图标绑定。
- 任务管理器若在重建前已打开，会继续缓存旧金色图标；关闭并重新打开任务管理器即可刷新。
- 全量测试：165 passed；编译检查退出码 0；发布包已重新构建。

## 2026-12-13 图标缓存路径隔离

- 对照验证确认：仅修改 EXE 内嵌图标不足以改变任务管理器沿用快捷方式应用身份时显示的图标。
- 正式发布运行目录由 `dist\CodexBalance\` 调整为 `dist\CodexBalanceRuntime\`，可执行文件仍名为 `CodexBalance.exe`。
- “Codex 荣耀启动”快捷方式仍使用原荣耀图标，但目标更新为 `dist\CodexBalanceRuntime\CodexBalance.exe`。
- 构建脚本、安装脚本、README 和仓库契约测试已同步新路径。
- 全量测试：167 passed；编译检查退出码 0；最终发布包已生成。

### 快捷方式 AppUserModelID 元数据

- 最终方案不再创建转发进程或额外程序。
- 在 `.lnk` 属性存储中写入 `System.AppUserModel.ID = CodexBalance.Overlay`，快捷方式可视图标仍保留原荣耀图标。
- `CodexBalance.Overlay` 在 HKCU 注册蓝色钱币 IconUri，任务管理器按该应用身份显示 CodexBalance 图标。
- 新建 `.lnk` 绑定时，`ShortcutService.adopt` 自动写入相同 AppUserModelID。
- 真实 Windows 快捷方式回归测试验证 AppUserModelID 可写入并读回；当前快捷方式读回值为 `CodexBalance.Overlay`。
- 全量测试：168 passed；编译检查退出码 0；最终发布包已重新构建。

### 独立进程文件名

- 任务管理器“进程”页仍会复用原 `CodexBalance.exe` 名称对应的荣耀应用图标缓存。
- 实际进程文件名改为 `CodexBalanceOverlay.exe`；可执行文件内嵌图标继续使用多尺寸蓝色钱币。
- “Codex 荣耀启动”快捷方式保留原金色荣耀图标，目标更新为 `CodexBalanceOverlay.exe`，参数仍为 `--launch-bound`。
- 快捷方式继续保留独立 AppUserModelID：`CodexBalance.Overlay`。
- 构建脚本、安装脚本、README、PyInstaller 配置和仓库契约测试已同步新文件名。
- 全量测试：168 passed；编译检查退出码 0；最终发布包已重新构建。
- 当前运行进程：`CodexBalanceOverlay.exe`，PID `5684`。
