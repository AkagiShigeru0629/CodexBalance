# 模型路由供应商映射 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 根据当前 Codex 对话的真实模型路由选择对应余额供应商，并在收起栏只显示供应商与余额。

**Architecture:** 新增只读路由目录，把 Codex thread/model、CC Switch provider catalog 和代理路由组合成 `thread_id -> provider` 映射。控制器把映射通过 CDP 推给浮层；浮层检测当前可见 composer 的 conversation ID并即时切换。

**Tech Stack:** Python 3.14、PySide6、SQLite 只读 URI、Qt WebSockets、QJSEngine/pytest。

**Spec:** `docs/superpowers/specs/2026-12-12-model-route-provider-mapping-design.md`

## Global Constraints

- 禁止通过模型名称或 `hy4` 等别名推断供应商。
- 同一模型可由多个 provider 提供，路由必须按 provider ID 或完整路由区分。
- 只读取 thread ID、模型路由、provider 目录与代理路由字段，不读取密钥或对话正文。
- 无法唯一解析时显示“未知供应商”和 `--`。
- 构建产物、数据库、日志和临时验收文件不得加入 Git。

## Review Focus

- 同一模型同时出现在 DeepSeek 与 Tencent catalog 时，必须选择当前 thread 的真实 provider。
- 页面同时挂载多个隐藏 composer 时，只能使用可见 composer 的 conversation ID。
- CC Switch 或 Codex 数据库被占用、缺失或 schema 不匹配时，应用不得崩溃或泄漏密钥。
- 对话切换后，无需手动刷新，收起栏应在下一次检测周期内更新供应商。
- 未知 provider 不得回退到 DeepSeek。

---

### Task 1: 只读模型路由目录

**Files:**
- Create: `src/codex_balance/routing.py`
- Test: `tests/test_routing.py`

**Interfaces:**
- Consumes: Codex `state_5.sqlite`、CC Switch `cc-switch.db`、`live-state.json`。
- Produces:
  - `ThreadRoute(provider_key: str | None, provider_label: str, model_id: str, display_name: str)`
  - `load_thread_routes(codex_home: Path, cc_switch_home: Path) -> dict[str, ThreadRoute]`

- [ ] **Step 1: Write failing route tests**

Add tests named `test_resolves_same_model_by_thread_provider_route`, `test_uses_latest_proxy_provider_for_thread`, `test_unknown_provider_does_not_fallback_to_deepseek`, and `test_missing_databases_returns_empty_routes`. Build temporary SQLite fixtures whose provider catalogs both contain `deepseek-flash`; the Tencent thread route is `ccs-hunyuan/deepseek-flash`.

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_routing.py -q`

Expected: collection fails because `codex_balance.routing` does not exist.

- [ ] **Step 3: Implement read-only route inventory**

Use SQLite URI `mode=ro`, extract only `json_extract(settings_config, '$.modelCatalog')`, and query only provider ID/name, thread ID/model, and proxy route columns. Resolve exact route first, then latest proxy provider per session, then unique catalog match.

- [ ] **Step 4: Run route tests**

Run: `python -m pytest tests/test_routing.py -q`

Expected: PASS.

### Task 2: 浮层按当前对话切换供应商

**Files:**
- Modify: `src/codex_balance/payload.py`
- Modify: `src/codex_balance/resources/overlay.js`
- Modify: `tests/test_payload.py`

**Interfaces:**
- Consumes: `build_overlay_expression(..., thread_routes: dict[str, dict] | None = None)`.
- Produces: `build_overlay_routes_expression(routes: dict[str, dict]) -> str`.
- Produces: `window.__codexBalanceApplyRoutes(routes)` in the overlay.

- [ ] **Step 1: Write failing overlay tests**

Add tests named `test_collapsed_summary_uses_visible_thread_provider`, `test_hidden_composer_thread_does_not_override_active_provider`, and `test_unknown_thread_route_shows_unknown_provider`.

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_payload.py -q`

Expected: new tests fail because route mapping and provider-only summary are missing.

- [ ] **Step 3: Implement route-aware rendering**

Embed `threadRoutes` in the initial config. Select the visible `[data-above-composer-conversation-id]`, update on a 1-second timer, and set the collapsed label directly from `route.provider_label`. Unknown routes render `未知供应商` and `--`.

- [ ] **Step 4: Run payload tests**

Run: `python -m pytest tests/test_payload.py -q`

Expected: PASS.

### Task 3: 控制器同步路由与实机验收

**Files:**
- Modify: `src/codex_balance/controller.py`
- Modify: `tests/test_controller.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: `load_thread_routes(...)` from Task 1 and `build_overlay_routes_expression(...)` from Task 2.
- Produces: controller route refresh timer and injected route map.

- [ ] **Step 1: Write failing controller tests**

Add `test_initial_payload_contains_thread_routes` and `test_route_refresh_pushes_updated_provider_map`.

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_controller.py -q -k route`

Expected: new tests fail because the controller has no route loader.

- [ ] **Step 3: Implement controller route synchronization**

Load routes before initial injection, refresh every 10 seconds, push changed maps through `build_overlay_routes_expression`, and stop the timer during `stop()`.

- [ ] **Step 4: Run full suite and build**

Run: `python -m pytest -q`

Run: `powershell -ExecutionPolicy Bypass -File scripts/build.ps1`

Expected: all tests pass, EXE smoke test succeeds, and ZIP is regenerated.

- [ ] **Step 5: Live acceptance**

Switch between a DeepSeek thread and `hy4-flash（Tencent Hunyuan）`, collapse the overlay, and verify it shows `DeepSeek` versus `腾讯云` without manual refresh.
