# Codex 余额内部浮层 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建一个可独立发布的 Windows 工具，通过本机 CDP 向 Codex 注入可拖动、可常驻、自动刷新的余额浮层。

**Architecture:** 独立 Python 应用发现并启动 Store 版 Codex，或附着到其他壁纸项目已开启的回环调试端口。应用在本机计算余额，通过带随机令牌的回环接口供注入脚本读取，再用 CDP 向 Codex 主页面注入隔离的 Shadow DOM 浮层。

**Tech Stack:** Python 3.11+、PySide6、psutil、Qt WebSockets、Windows `ctypes`、pytest、pytest-qt、PyInstaller。

**Spec:** `docs/superpowers/specs/2026-12-09-codex-balance-overlay-design.md`

## Global Constraints

- 目标平台仅为 Windows 10/11 x64。
- Python 最低版本为 3.11。
- 新项目根目录为 `D:\codex项目\余额监控`。
- 不导入、复制或运行时依赖 `D:\codex项目\codex开屏`。
- 不修改 Microsoft Store 版 Codex 安装目录。
- 不替换官方 Codex 快捷方式。
- 不静默结束或重启正在运行的 Codex；用户未点击确认时不得停止 Codex。
- CDP 地址只允许 `127.0.0.1`；余额接口只绑定回环地址。
- 余额接口每次启动生成新令牌；无令牌请求必须返回 401。
- 密钥只读取 `DEEPSEEK_API_KEY`、`TENCENT_SECRET_ID`、`TENCENT_SECRET_KEY`。
- 注入页面、日志、测试快照和仓库文件不得包含真实密钥或令牌。
- 缺失、超时和错误余额必须显示 `--`，不得显示为 `0`。
- 浮层根节点 ID 固定为 `codex-balance-overlay-root`，重复注入必须复用或替换同一根节点。
- 项目当前未初始化 Git；未经秋月大人另行授权不执行 `git init`、提交、推送或发布。
- 每项任务以测试和本机验证作为完成门槛，不设置 commit 步骤。

## Review Focus

- 其他壁纸启动器启动的 Codex 没有调试端口时，程序应显示可操作提示，而不是反复重试或结束 Codex。
- 同时存在多个 DevTools 页面时，程序应只选择唯一 Codex 主页面，避免注入菜单、弹窗或辅助窗口。
- Codex 页面刷新或 CDP 重连后，只能保留一个浮层根节点。
- DeepSeek 或腾讯云返回 null、非 2xx、业务错误或超时时，页面必须显示 `--` 和原因。
- 任意本机网页无令牌访问余额服务时，不得拿到金额数据。

---

### Task 1: 项目骨架与余额核心

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `src/codex_balance/__init__.py`
- Create: `src/codex_balance/models.py`
- Create: `src/codex_balance/balance.py`
- Test: `tests/test_balance.py`

**Interfaces:**
- Consumes: Python standard library `json`, `os`, `pathlib`, `urllib`, `hashlib`, `hmac`, `datetime`, `decimal`.
- Produces: `parse_model_provider(text: str) -> str | None`
- Produces: `resolve_provider(raw_name: str | None) -> str | None`
- Produces: `ProviderBalance` dataclass with `provider`, `label`, `ok`, `total: Decimal | None`, `currency`, `detail`, `error`, `cached`, `age_seconds`.
- Produces: `BalanceSnapshot` dataclass with `active`, `raw_provider`, `providers`, `cached`, `age_seconds`, `fetched_at`.
- Produces: `BalanceService.snapshot(force: bool = False) -> BalanceSnapshot`.

- [ ] **Step 1: Write failing balance tests**

Add tests named `test_parse_top_level_provider`, `test_custom_maps_to_deepseek`, `test_zero_is_not_missing`, `test_null_deepseek_amount_is_failure`, `test_tencent_cents_convert_to_yuan`, `test_business_error_is_failure`, `test_failure_is_not_cached`, and `test_force_bypasses_cache`.

- [ ] **Step 2: Run balance tests and verify failure**

Run: `python -m pytest tests/test_balance.py -v`

Expected: collection fails because `codex_balance.balance` does not exist.

- [ ] **Step 3: Implement models and balance service**

Implement the interfaces above with injected `fetcher`, `env`, and `clock` dependencies for deterministic tests. Use a 10-second HTTP timeout and a 180-second success-only cache.

- [ ] **Step 4: Run balance tests**

Run: `python -m pytest tests/test_balance.py -v`

Expected: all balance tests pass; failure values remain `None`, while real zero remains `Decimal("0")`.

### Task 2: 令牌保护的本机余额接口

**Files:**
- Create: `src/codex_balance/bridge.py`
- Test: `tests/test_bridge.py`

**Interfaces:**
- Consumes: `BalanceService.snapshot(force: bool = False) -> BalanceSnapshot` from Task 1.
- Produces: `BalanceBridge.start(service: BalanceService) -> BridgeInfo`.
- Produces: `BridgeInfo(base_url: str, token: str, close: Callable[[], None])`.
- Produces endpoints: `GET /health`, `GET /api/snapshot`, `POST /api/refresh`.

- [ ] **Step 1: Write failing bridge tests**

Add tests named `test_bridge_binds_only_loopback`, `test_missing_token_returns_401`, `test_wrong_token_returns_401`, `test_snapshot_endpoint_returns_json`, `test_refresh_uses_force_true`, `test_unknown_route_returns_404`, and `test_bridge_close_releases_port`.

- [ ] **Step 2: Run bridge tests and verify failure**

Run: `python -m pytest tests/test_bridge.py -v`

Expected: collection fails because `codex_balance.bridge` does not exist.

- [ ] **Step 3: Implement the bridge**

Use `ThreadingHTTPServer` bound to `127.0.0.1`, port `0`, a 32-byte URL-safe token, constant-time token comparison, and `Cache-Control: no-store`. CORS may return `Access-Control-Allow-Origin: *` without credentials because the random token is the authorization boundary.

- [ ] **Step 4: Run bridge tests**

Run: `python -m pytest tests/test_bridge.py -v`

Expected: all bridge tests pass and every data response verifies the token.

### Task 3: Codex 发现与启动

**Files:**
- Create: `src/codex_balance/runtime.py`
- Test: `tests/test_runtime.py`

**Interfaces:**
- Produces: `CodexPackage(app_id: str, version: str, install_path: str)`.
- Produces: `RunningCodex(pid: int, executable: str, debug_port: int | None)`.
- Produces: `discover_codex_packages() -> tuple[CodexPackage, ...]`.
- Produces: `select_codex_package(packages: Sequence[CodexPackage]) -> CodexPackage | None`.
- Produces: `find_running_codex(packages: Sequence[CodexPackage], process_source: Callable[[], Iterable[ProcessInfo]]) -> RunningCodex | None`.
- Produces: `activate_codex(package: CodexPackage, debug_port: int) -> int`.

- [ ] **Step 1: Write failing runtime tests**

Add tests named `test_selects_highest_installed_version`, `test_finds_store_codex_process`, `test_extracts_loopback_debug_port`, `test_rejects_non_loopback_debug_address`, `test_no_debug_port_is_reported`, and `test_activation_arguments_are_exact`.

- [ ] **Step 2: Run runtime tests and verify failure**

Run: `python -m pytest tests/test_runtime.py -v`

Expected: collection fails because `codex_balance.runtime` does not exist.

- [ ] **Step 3: Implement Store package and activation adapters**

Discover Store packages from the current-user AppX package data. Implement `IApplicationActivationManager` with `ctypes`; activation arguments must be exactly `--remote-debugging-address=127.0.0.1 --remote-debugging-port=<port>`.

- [ ] **Step 4: Implement process discovery**

Use an injected process-source function in tests and `psutil` at runtime. Extract only an explicit loopback debugging port from the Codex main executable.

- [ ] **Step 5: Run runtime tests**

Run: `python -m pytest tests/test_runtime.py -v`

Expected: all runtime tests pass; no test launches or stops a real Codex process.

### Task 4: CDP 目标发现与客户端

**Files:**
- Create: `src/codex_balance/cdp.py`
- Test: `tests/test_cdp.py`

**Interfaces:**
- Produces: `CdpPage(target_id: str, url: str, websocket_url: str)`.
- Produces: `discover_codex_page(port: int, fetcher: Callable[[str], bytes]) -> CdpPage`.
- Produces: `CdpClient.connect(websocket_url: str) -> None`.
- Produces: `CdpClient.evaluate(expression: str, timeout_ms: int = 5000) -> int` returning a request ID; the result arrives through `evaluation_finished(request_id: int, result: object)`.
- Produces: `CdpClient.add_init_script(expression: str, timeout_ms: int = 5000) -> int` returning a request ID; completion arrives through the same signal.

- [ ] **Step 1: Write failing CDP tests**

Add tests named `test_accepts_only_loopback_websocket`, `test_selects_main_codex_page`, `test_rejects_ambiguous_codex_pages`, `test_rejects_auxiliary_page`, `test_evaluate_returns_by_value`, and `test_init_script_is_registered`.

- [ ] **Step 2: Run CDP tests and verify failure**

Run: `python -m pytest tests/test_cdp.py -v`

Expected: collection fails because `codex_balance.cdp` does not exist.

- [ ] **Step 3: Implement target discovery**

Request `/json/list` with proxy disabled and redirects rejected. Validate `type == "page"`, `app://-/index.html`, and exact loopback WebSocket URL.

- [ ] **Step 4: Implement the Qt WebSocket CDP client**

Implement request IDs, timeout handling, `Runtime.evaluate`, and `Page.addScriptToEvaluateOnNewDocument` using fake sockets in unit tests.

- [ ] **Step 5: Run CDP tests**

Run: `python -m pytest tests/test_cdp.py -v`

Expected: all CDP tests pass without opening a real debugging port.

### Task 5: Shadow DOM 余额浮层与幂等注入

**Files:**
- Create: `src/codex_balance/resources/overlay.js`
- Create: `src/codex_balance/resources/overlay.css`
- Create: `src/codex_balance/payload.py`
- Test: `tests/test_payload.py`

**Interfaces:**
- Consumes: `BridgeInfo` from Task 2 and `BalanceSnapshot` from Task 1.
- Produces: `build_overlay_expression(assets_root: Path, bridge: BridgeInfo, snapshot: BalanceSnapshot) -> str`.
- Produces DOM root ID `codex-balance-overlay-root`.

- [ ] **Step 1: Write failing payload tests**

Add tests named `test_payload_contains_bridge_url_and_token`, `test_payload_has_no_api_keys`, `test_payload_uses_shadow_dom`, `test_payload_reuses_existing_root`, `test_failure_snapshot_renders_placeholder`, and `test_payload_contains_restore_shortcut`.

- [ ] **Step 2: Run payload tests and verify failure**

Run: `python -m pytest tests/test_payload.py -v`

Expected: collection fails because `codex_balance.payload` does not exist.

- [ ] **Step 3: Implement the overlay assets**

Implement the draggable card, collapse state, manual refresh, 60-second refresh, error rendering, saved position, and `Ctrl+Alt+Shift+B` cleanup. Dynamic text must use `textContent`.

- [ ] **Step 4: Implement payload assembly**

Inject JSON-escaped bridge URL, token, and initial snapshot into the script. Escape `</script>` and U+2028/U+2029 safely.

- [ ] **Step 5: Run payload tests**

Run: `python -m pytest tests/test_payload.py -v`

Expected: all payload tests pass; generated expression contains no credential names or values.

### Task 6: 会话编排与托盘应用

**Files:**
- Create: `src/codex_balance/controller.py`
- Create: `src/codex_balance/app.py`
- Create: `src/codex_balance/__main__.py`
- Test: `tests/test_controller.py`
- Test: `tests/test_app_smoke.py`

**Interfaces:**
- Consumes: Tasks 1-5 interfaces.
- Produces: `OverlayMode = Literal["attached", "launched", "needs_restart", "error"]`.
- Produces: `OverlaySession(mode: OverlayMode, port: int | None, message: str)`.
- Produces: `OverlayController.connect_or_launch(confirm_restart: Callable[[str], bool]) -> OverlaySession`.
- Produces: `OverlayController.stop() -> None`.
- Produces CLI entry `codex-balance`.

- [ ] **Step 1: Write failing controller tests**

Add tests named `test_attaches_to_existing_debug_port`, `test_launches_when_codex_absent`, `test_does_not_restart_without_confirmation`, `test_reattaches_after_page_reload`, `test_retries_with_bounded_attempts`, and `test_stop_releases_bridge_and_cdp`.

- [ ] **Step 2: Run controller tests and verify failure**

Run: `python -m pytest tests/test_controller.py -v`

Expected: collection fails because `codex_balance.controller` does not exist.

- [ ] **Step 3: Implement controller state transitions**

Reuse an existing debug-enabled Codex when possible; otherwise launch a new one. Never stop Codex unless `confirm_restart` returns true. Bound the wait and reconnect loops.

- [ ] **Step 4: Write failing app smoke tests**

Add tests named `test_app_starts_offscreen`, `test_tray_menu_has_inject_and_quit`, `test_status_reports_no_debug_port`, and `test_app_quit_calls_controller_stop`.

- [ ] **Step 5: Implement Qt application and tray**

Create a headless-safe application entry point, single-instance guard, tray actions for attach/reinject/quit, and readable status messages. Do not create a native balance window; UI lives inside Codex.

- [ ] **Step 6: Run controller and app tests**

Run: `python -m pytest tests/test_controller.py tests/test_app_smoke.py -v`

Expected: all tests pass under `QT_QPA_PLATFORM=offscreen`.

### Task 7: 打包、安装文档与真实宿主验收

**Files:**
- Create: `README.md`
- Create: `LICENSE`
- Create: `scripts/build.ps1`
- Create: `scripts/install-shortcut.ps1`
- Create: `packaging/codex_balance.spec`
- Test: `tests/test_repository_contract.py`

**Interfaces:**
- Produces: `dist/CodexBalance/CodexBalance.exe`.
- Produces: `dist/CodexBalance-win-x64.zip`.
- Produces: desktop shortcut `Codex Balance.lnk` without replacing the official shortcut.

- [ ] **Step 1: Write failing repository contract tests**

Add tests named `test_license_exists`, `test_readme_documents_windows_only`, `test_readme_documents_smart_screen_risk`, `test_build_script_builds_windowed_exe`, `test_install_script_does_not_replace_official_shortcut`, and `test_build_and_secret_files_are_gitignored`.

- [ ] **Step 2: Run repository tests and verify failure**

Run: `python -m pytest tests/test_repository_contract.py -v`

Expected: tests fail because release files do not exist.

- [ ] **Step 3: Implement build and shortcut scripts**

Build with PyInstaller `--windowed`; include overlay assets and icon. Install only a new shortcut with an explicit target and working directory.

- [ ] **Step 4: Write README and license**

Document installation, required environment variables, attach limitations, privacy, restore shortcut, uninstallation, GitHub release size, unsupported versions, and SmartScreen behavior.

- [ ] **Step 5: Run all automated tests**

Run: `python -m pytest -v`

Expected: full suite passes with no real Codex, credential, or network side effects.

- [ ] **Step 6: Build and smoke-test package**

Run: `powershell -ExecutionPolicy Bypass -File scripts/build.ps1`

Expected: windowed EXE starts offscreen smoke mode, ZIP contains EXE, README, LICENSE, and overlay assets, and no logs or secrets are packaged.

- [ ] **Step 7: Manual acceptance with real Codex**

Perform the following after explicit user approval to restart or launch Codex:

1. Cold-start through `CodexBalance.exe`; verify one balance overlay appears without a chat command.
2. Drag and fold the overlay; switch chats; verify it persists.
3. Wait through one automatic refresh and use manual refresh.
4. Completely exit Codex; launch another wallpaper project that enables CDP; run `CodexBalance.exe`; verify it attaches without restarting Codex.
5. Start Codex without a debug port; verify a clear `needs_restart` message and no automatic process termination.
6. Press `Ctrl+Alt+Shift+B`; verify the overlay root is removed and no duplicate appears after manual reinjection.

Expected: all six checks pass or are recorded as explicit Codex-version limitations.
