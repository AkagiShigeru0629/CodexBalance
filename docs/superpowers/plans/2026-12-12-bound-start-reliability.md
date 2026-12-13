# Codex Balance 绑定启动可靠性实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 通过 Windows Shell 启动绑定的第三方启动器，并为绑定启动链路提供可核查日志和可见错误提示。

**Architecture:** `BoundLauncher` 保留现有的启动器优先流程，只把第三方启动器调用从直接进程创建改为 ShellExecute；应用层负责配置运行日志、显示启动状态，并在最终失败时弹窗。

**Tech Stack:** Python 3.14、PySide6、Windows ShellExecute、pytest、pytest-qt

**Spec:** `docs/superpowers/specs/2026-12-12-bound-start-reliability-design.md`

## Global Constraints

- 只支持 Windows 10/11 x64。
- 第三方启动器必须最终让 Codex 开启 `127.0.0.1` 调试端口。
- 不自动结束、重启或静默接管 Codex 与快捷方式。
- 日志不得包含认证、余额、聊天或快捷方式文件正文。
- 仓库尚无提交且用户尚未授权提交；本计划不执行 `git commit` 或 `git push`。
- 代码注释使用中文，测试名称表达用户可见行为。

## Review Focus

- 启动器路径包含中文或空格时，ShellExecute 仍应收到完整目标。
- Shell 启动抛出系统错误时，用户应看到可读错误，同时程序不得崩溃。
- 启动器失败后，下一次“重新连接”仍应可用。
- 绑定缺失时，不应弹启动错误，也不应启动任意目标。
- 启动日志写入失败时，不应阻止 Codex 或余额浮层的核心流程。

---

### Task 1: 使用 Windows Shell 启动第三方启动器

**Files:**
- Modify: `src/codex_balance/launcher.py`
- Test: `tests/test_launcher.py`

**Interfaces:**
- Consumes: `LauncherBinding.launcher_path: str | None`、`LauncherBinding.arguments: str`、`LauncherBinding.working_directory: str | None`
- Produces: `BoundLauncher(..., shell_launcher: Callable[[Path, str, Path], None] = _startfile_launcher)`

- [ ] **Step 1: 写失败测试**

把现有 Popen 断言改为 ShellExecute 断言，并新增失败测试：

```python
def test_third_party_binding_uses_windows_shell(...):
    ...
    assert shell_calls == [
        (executable, "--profile 荣耀", launcher_dir)
    ]


def test_shell_launch_failure_is_reported(tmp_path):
    def fail_launch(target, arguments, working_directory):
        raise OSError("拒绝访问")

    with pytest.raises(LauncherStartError, match="无法启动第三方启动器"):
        bound.launch(binding)
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/test_launcher.py -v`

Expected: FAIL，因为 `BoundLauncher` 尚不接受 `shell_launcher`，仍调用 `popen_factory`。

- [ ] **Step 3: 实现 ShellExecute 启动**

在 `launcher.py` 中新增 `_startfile_launcher(target: Path, arguments: str, working_directory: Path) -> None`，内部使用 `os.startfile`；`_launch_third_party` 改为调用注入的 `shell_launcher`。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/test_launcher.py -v`

Expected: PASS。

### Task 2: 增加绑定启动运行日志

**Files:**
- Create: `src/codex_balance/runtime_logging.py`
- Modify: `src/codex_balance/app.py`
- Modify: `src/codex_balance/launcher.py`
- Test: `tests/test_app_smoke.py`

**Interfaces:**
- Consumes: `app_data: Path`
- Produces: `configure_runtime_logging(app_data: Path) -> Path`，返回日志文件路径

- [ ] **Step 1: 写失败测试**

新增测试，使用临时 `LOCALAPPDATA`、绑定启动和假控制器，断言日志依次包含启动请求与最终结果：

```python
def test_bound_start_writes_runtime_log(...):
    ...
    assert "bound_start" in text
    assert "connect_finished mode=error" in text
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/test_app_smoke.py -k runtime_log -v`

Expected: FAIL，因为运行日志尚不存在。

- [ ] **Step 3: 实现日志配置和关键记录**

`configure_runtime_logging` 创建 `%LOCALAPPDATA%\CodexBalance\logs\runtime.log`，向 `codex_balance` logger 添加 UTF-8 文件处理器，重复调用不叠加处理器。日志目录创建失败时返回路径并允许调用方继续运行。`app.py` 在绑定启动前后记录阶段；`launcher.py` 记录启动器请求、成功与失败。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/test_app_smoke.py -k runtime_log -v`

Expected: PASS。

### Task 3: 显示启动状态和最终错误

**Files:**
- Modify: `src/codex_balance/app.py`
- Test: `tests/test_app_smoke.py`

**Interfaces:**
- Consumes: `OverlaySession.mode: str`、`OverlaySession.message: str`
- Produces: `CodexBalanceApplication._report_bound_error(message: str) -> None`

- [ ] **Step 1: 写失败测试**

```python
def test_bound_start_shows_one_error_dialog(qapp):
    app = _app(qapp, auto_attach=False, bound_start=True)
    app.controller.session = OverlaySession(
        "error", None, "无法启动第三方启动器：拒绝访问"
    )
    messages = []
    app._show_warning = lambda title, message: messages.append(
        (title, message)
    )

    app._bound_attach_now()

    assert messages == [
        ("Codex Balance", "无法启动第三方启动器：拒绝访问")
    ]
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/test_app_smoke.py::test_bound_start_shows_one_error_dialog -v`

Expected: FAIL，因为当前只更新托盘文字。

- [ ] **Step 3: 实现状态与错误反馈**

绑定启动开始时，如托盘存在则显示“正在启动 Codex”。即使未显示托盘，也继续启动流程。`connect_bound` 返回 `error` 后调用一次 `_show_warning`，并记录同一错误。`needs_restart`、缺绑定和其他非错误状态不弹此错误。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/test_app_smoke.py::test_bound_start_shows_one_error_dialog -v`

Expected: PASS。

### Task 4: 全量验证与打包冒烟

**Files:**
- Modify: `README.md`（仅在日志路径和错误提示行为需要同步时）
- Modify: `docs/superpowers/plans/2026-12-12-launcher-binding.md`（追加执行记录）

**Interfaces:**
- Consumes: Task 1-3 的完成实现
- Produces: 可交付的测试结果和 Windows 发布包

- [ ] **Step 1: 运行全量测试**

Run: `pytest -q`

Expected: 全部通过。

- [ ] **Step 2: 运行编译检查**

Run: `python -m compileall -q src`

Expected: 退出码 0。

- [ ] **Step 3: 重建 PyInstaller 发布包**

Run: 项目现有发布脚本。

Expected: `dist\CodexBalance\CodexBalance.exe` 更新。

- [ ] **Step 4: 运行打包冒烟**

Run: `dist\CodexBalance\CodexBalance.exe --smoke-test`

Expected: 退出码 0。

- [ ] **Step 5: 记录结果并停止**

把修改文件、验证命令、结果、未验证内容和真实冷启动测试步骤写入计划执行记录。不提交、不推送，等待用户选择冷启动验收时间。
