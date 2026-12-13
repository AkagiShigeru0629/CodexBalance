# Codex 会话启动余额监控与浮窗自清理 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 Codex `SessionStart` 钩子在每个 Codex 主程序生命周期里自动启动余额监控一次，并在监控失联后让页面浮窗自行清理。

**Architecture:** 新增会话启动模块，用 Codex 主进程指纹判断是否跨过一次 Codex 重启；CLI 增加 `--session-start` 与 hook 安装/卸载模式。浮层增加心跳自清理；控制器健康检查改为发送心跳。

**Tech Stack:** Python 3.14、PySide6、psutil、pytest、Codex user-level Hooks、PyInstaller。

**Spec:** `docs/superpowers/specs/2026-12-12-codex-session-launch-and-overlay-cleanup-design.md`

## Global Constraints

- 不写 Windows 启动文件夹、注册表 Run 项或任务计划程序。
- 不做常驻 Codex 看守进程。
- 不覆盖“打开 Codex 窗口但完全没有会话活动”的场景。
- 用户手动关闭余额监控后，同一 Codex 主进程生命周期内不得自动拉起。
- 不读取对话正文、密钥、认证头或请求内容。
- 不自动提交 Git；提交需要用户单独授权。当前仓库尚无提交。
- 实际写入 `~/.codex/hooks.json` 前必须再次取得用户确认。

## Review Focus

- Codex 主进程识别：带本机调试端口的主进程被关闭重建后指纹必须变化；普通 `codex.exe` 对话子进程不应该改变指纹。测试放在 Task 1。
- 手动关闭语义：同一指纹下即使 `--session-start` 多次调用，也不得启动监控。测试放在 Task 1。
- Hook 配置安全：安装必须保留已有 hooks；卸载只删除本项目条目；配置损坏不得被静默覆盖。测试放在 Task 2。
- 心跳自清理：监控进程被强杀后页面浮窗应在约 30 秒后自行移除；正常收到心跳时不得移除。测试放在 Task 3。
- 重复实例：余额监控已运行时会话钩子不得再启动一个实例。测试放在 Task 1。

---

### Task 1: 会话启动判定模块

**Files:**
- Create: `src/codex_balance/session_launch.py`
- Test: `tests/test_session_launch.py`

**Interfaces:**
- Consumes: `codex_balance.runtime.CODEX_MAIN_PROCESS_NAMES`, `codex_balance.runtime.extract_loopback_debug_port`
- Produces:
  - `ProcessSnapshot(pid: int, executable: str, cmdline: str, create_time: float)`
  - `psutil_process_snapshots() -> Iterable[ProcessSnapshot]`
  - `codex_main_snapshot(process_source: Callable[[], Iterable[ProcessSnapshot]] = psutil_process_snapshots) -> ProcessSnapshot | None`
  - `fingerprint(snapshot: ProcessSnapshot | None) -> str | None`
  - `should_start(current: str | None, marker: str | None) -> bool`
  - `read_marker(path: Path) -> str | None`
  - `write_marker(path: Path, value: str) -> None`
  - `monitor_is_running(executable: Path, process_source: Callable[[], Iterable[ProcessSnapshot]] = psutil_process_snapshots) -> bool`
  - `spawn_monitor(executable: Path, *, popen_factory: Callable = subprocess.Popen) -> None`
  - `run_session_start(*, marker_path: Path | None = None, executable: Path | None = None, process_source=psutil_process_snapshots, spawn=spawn_monitor) -> int`

- [ ] **Step 1: Write failing tests for process snapshot and fingerprint**

```python
def test_codex_main_snapshot_prefers_debug_port_process():
    snapshots = [
        ProcessSnapshot(10, r"C:\Apps\Codex\codex.exe", "--session", 100.0),
        ProcessSnapshot(20, r"C:\Apps\Codex\ChatGPT.exe", "--remote-debugging-address=127.0.0.1 --remote-debugging-port=5196", 200.0),
    ]
    assert codex_main_snapshot(lambda: snapshots).pid == 20


def test_fingerprint_changes_with_pid_or_create_time():
    first = ProcessSnapshot(20, "ChatGPT.exe", "", 200.0)
    assert fingerprint(first) != fingerprint(ProcessSnapshot(21, "ChatGPT.exe", "", 200.0))
    assert fingerprint(first) != fingerprint(ProcessSnapshot(20, "ChatGPT.exe", "", 201.0))
```

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-session-launch-tmp' tests/test_session_launch.py`

Expected: FAIL because `session_launch` does not exist.

- [ ] **Step 3: Implement process snapshot and fingerprint**

Implement the four signatures above. `codex_main_snapshot` must ignore processes with `--type`, prefer a loopback debug port process, then fall back to a Codex main process name candidate. `fingerprint` returns `f"{pid}:{int(create_time * 1000)}"` or `None`.

- [ ] **Step 4: Write failing tests for marker and start decision**

```python
def test_should_start_only_when_current_differs_from_marker():
    assert should_start("new", "old") is True
    assert should_start("same", "same") is False
    assert should_start(None, "old") is False


def test_read_marker_returns_none_for_corrupt_json(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{", encoding="utf-8")
    assert read_marker(path) is None
```

- [ ] **Step 5: Implement marker and decision**

Implement `read_marker`, `write_marker`, and `should_start`. `write_marker` writes JSON with key `fingerprint` via a temp file and `Path.replace`. Corrupt or missing files return `None`.

- [ ] **Step 6: Write failing tests for orchestration**

```python
def test_run_session_start_does_not_spawn_for_same_fingerprint(tmp_path, monkeypatch):
    marker = tmp_path / "state.json"
    write_marker(marker, "20:200000")
    spawned = []
    run_session_start(
        marker_path=marker,
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [ProcessSnapshot(20, "ChatGPT.exe", "", 200.0)],
        spawn=lambda path: spawned.append(path),
    )
    assert spawned == []


def test_run_session_start_spawns_for_new_fingerprint(tmp_path):
    marker = tmp_path / "state.json"
    spawned = []
    run_session_start(
        marker_path=marker,
        executable=Path("CodexBalance.exe"),
        process_source=lambda: [ProcessSnapshot(21, "ChatGPT.exe", "", 200.0)],
        spawn=lambda path: spawned.append(path),
    )
    assert spawned == [Path("CodexBalance.exe")]
    assert read_marker(marker) == "21:200000"


def test_run_session_start_does_not_spawn_when_monitor_running(tmp_path):
    marker = tmp_path / "state.json"
    spawned = []
    processes = [
        ProcessSnapshot(21, "ChatGPT.exe", "", 200.0),
        ProcessSnapshot(99, r"D:\CodexBalance\CodexBalance.exe", "", 300.0),
    ]
    run_session_start(
        marker_path=marker,
        executable=Path(r"D:\CodexBalance\CodexBalance.exe"),
        process_source=lambda: processes,
        spawn=lambda path: spawned.append(path),
    )
    assert spawned == []
```

- [ ] **Step 7: Implement orchestration and spawn guard**

Implement `monitor_is_running`, `spawn_monitor`, and `run_session_start`. `run_session_start` must return 0 on every expected path. It writes the new marker before spawning. `spawn_monitor` uses `CREATE_NO_WINDOW | DETACHED_PROCESS` on Windows. If `monitor_is_running` is true, it does not spawn.

- [ ] **Step 8: Run Task 1 tests**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-session-launch-tmp' tests/test_session_launch.py`

Expected: PASS.

---

### Task 2: CLI modes and Codex hook config

**Files:**
- Create: `src/codex_balance/hook_config.py`
- Create: `tests/test_hook_config.py`
- Modify: `src/codex_balance/__main__.py`
- Modify: `tests/test_app_smoke.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: Task 1 `run_session_start`
- Produces:
  - `class HookConfigError(RuntimeError)`
  - `build_hook_payload(executable: Path) -> dict[str, object]`
  - `install_hook(config_path: Path, executable: Path) -> bool`
  - `remove_hook(config_path: Path) -> bool`
  - `HOOK_MATCHER = "startup|resume"`

- [ ] **Step 1: Write failing hook config tests**

```python
def test_install_hook_preserves_existing_hooks(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text(json.dumps({"hooks": {"SessionEnd": ["keep"]}}), encoding="utf-8")
    assert install_hook(path, Path(r"D:\CodexBalance\CodexBalance.exe")) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["hooks"]["SessionEnd"] == ["keep"]
    assert "SessionStart" in data["hooks"]


def test_remove_hook_preserves_other_session_start_hooks(tmp_path):
    path = tmp_path / "hooks.json"
    payload = {"hooks": {"SessionStart": ["other", build_hook_payload(Path("CodexBalance.exe"))]}}
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert remove_hook(path) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["hooks"]["SessionStart"] == ["other"]


def test_install_hook_raises_on_corrupt_config(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(HookConfigError):
        install_hook(path, Path("CodexBalance.exe"))
```

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-hook-config-tmp' tests/test_hook_config.py`

Expected: FAIL because `hook_config` does not exist.

- [ ] **Step 3: Implement hook config**

Implement the signatures above. Identify this project's hook by a command containing `--session-start`. Use `subprocess.list2cmdline([str(executable), "--session-start"])` for `command` and `commandWindows`, with `type: "command"`, `timeout: 5`, and matcher `HOOK_MATCHER`. Invalid JSON raises `HookConfigError`. Write the config atomically through a temp file and `Path.replace`.

- [ ] **Step 4: Write failing CLI dispatch tests**

```python
def test_main_dispatches_session_start(monkeypatch):
    called = []
    monkeypatch.setattr(session_launch, "run_session_start", lambda: called.append("start") or 0)
    assert __main__.main(["CodexBalance.exe", "--session-start"]) == 0
    assert called == ["start"]
```

- [ ] **Step 5: Implement CLI dispatch**

In `src/codex_balance/__main__.py`, dispatch `--session-start`, `--install-codex-hook`, and `--remove-codex-hook` before importing `codex_balance.app.main`. Use packaged `sys.executable` as hook target. Print a short reminder to run `/hooks` after install. Normal flags continue to call `app.main`.

- [ ] **Step 6: Update README**

Document the three modes, the `~/.codex/hooks.json` path, and the `/hooks` trust step. State that the hook does not relaunch the monitor after manual quit until Codex main process restarts.

- [ ] **Step 7: Run Task 2 tests**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-hook-config-tmp' tests/test_hook_config.py tests/test_app_smoke.py`

Expected: PASS.

---

### Task 3: Overlay heartbeat self-cleanup

**Files:**
- Modify: `src/codex_balance/payload.py`
- Modify: `src/codex_balance/controller.py`
- Modify: `src/codex_balance/resources/overlay.js`
- Modify: `tests/test_payload.py`
- Modify: `tests/test_controller.py`

**Interfaces:**
- Produces: `build_overlay_heartbeat_expression() -> str`
- Overlay globals: `window.__codexBalanceHeartbeat`
- Overlay constants: `HEARTBEAT_TIMEOUT_MS = 30000`, `HEARTBEAT_CHECK_MS = 5000`

- [ ] **Step 1: Write failing payload test**

```python
def test_heartbeat_expression_calls_overlay_heartbeat():
    expression = build_overlay_heartbeat_expression()
    assert "window.__codexBalanceHeartbeat" in expression
```

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-heartbeat-tmp' tests/test_payload.py -k heartbeat`

Expected: FAIL because the builder does not exist.

- [ ] **Step 3: Implement heartbeat expression and controller health call**

Add `build_overlay_heartbeat_expression()` to `payload.py`. Change `OverlayController._check_cdp_health` to evaluate that expression with the existing timeout.

- [ ] **Step 4: Write failing overlay tests**

```python
def test_heartbeat_refreshes_last_host_time():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))
    assert engine.evaluate("typeof window.__codexBalanceHeartbeat").toString() == "function"


def test_stale_heartbeat_removes_overlay():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))
    engine.evaluate("__now += 40000; __intervals.find(function(i){ return i.delay === 5000; }).handler();")
    assert engine.evaluate("__rootHost === null").toBool() is True
```

Add a controlled `Date.now` and `__now` to the QJSEngine harness in `tests/test_payload.py` before evaluating the overlay.

- [ ] **Step 5: Implement overlay heartbeat**

In `overlay.js`: initialize `lastHostSeenAt = Date.now()`; register `window.__codexBalanceHeartbeat`; add a 5000 ms interval that cleans up and removes `host` after 30000 ms without heartbeat; clear the heartbeat global and watchdog timer in `cleanup()`. Snapshot and route updates must also refresh `lastHostSeenAt`.

- [ ] **Step 6: Write controller test**

```python
def test_health_check_sends_heartbeat():
    controller = _controller(process_source=_running_codex_process())
    controller.connect_or_launch(lambda message: False)
    controller._check_cdp_health()
    assert any("__codexBalanceHeartbeat" in expression for expression in StubCdp.instances[0].expressions)
    controller.stop()
```

- [ ] **Step 7: Run Task 3 tests**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-heartbeat-tmp' tests/test_payload.py tests/test_controller.py`

Expected: PASS.

---

### Task 4: Full verification, build, and live acceptance checklist

**Files:**
- Modify: `README.md`
- Regenerate: `dist/CodexBalance/CodexBalance.exe`
- Regenerate: `dist/CodexBalance-win-x64.zip`

**Interfaces:**
- Consumes: all previous tasks

- [ ] **Step 1: Run full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp='.pytest-final-tmp'`

Expected: PASS.

- [ ] **Step 2: Rebuild release artifacts**

Explain to the user that `build/` and `dist/` will be overwritten and are recoverable from source. After approval, run: `powershell -ExecutionPolicy Bypass -File scripts\build.ps1`.

Expected: EXE smoke test passes; ZIP regenerated.

- [ ] **Step 3: Live acceptance checks**

Manual checks after installing the hook and user completes `/hooks` trust:

1. Close Codex, reopen it, start/resume a session: balance monitor starts once.
2. Manually quit balance monitor, start a new session in the same Codex process: monitor stays closed.
3. Force-kill balance monitor: old overlay disappears within about 30 seconds.
4. Normal tray quit: overlay disappears immediately.

- [ ] **Step 4: Clean temporary test directories**

Remove only agent-created `.pytest-*-tmp` directories after verifying they are inside the project root.

- [ ] **Step 5: Report results**

Report modified files, test results, build artifacts, remaining manual checks, and whether `~/.codex/hooks.json` was changed.
