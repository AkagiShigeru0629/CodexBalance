from decimal import Decimal
from pathlib import Path
import json
import re

import pytest
from PySide6.QtQml import QJSEngine

from codex_balance.bridge import BridgeInfo
from codex_balance.models import BalanceSnapshot, ProviderBalance
from codex_balance.routing import DEFAULT_ROUTE_KEY
from codex_balance.payload import (
    build_overlay_expression,
    build_overlay_heartbeat_expression,
    build_overlay_routes_expression,
    build_overlay_update_expression,
)


ASSETS = Path(__file__).parents[1] / "src" / "codex_balance" / "resources"


@pytest.fixture(autouse=True)
def _qt_application(qapp):
    return qapp


def _snapshot(ok=True):
    return BalanceSnapshot(
        active="deepseek",
        raw_provider="custom",
        providers=(
            ProviderBalance(
                provider="deepseek",
                label="DeepSeek",
                ok=ok,
                total=Decimal("12.34") if ok else None,
                detail="余额可用" if ok else "",
                error="" if ok else "密钥无效",
            ),
            ProviderBalance(
                provider="tencent",
                label="腾讯云",
                ok=True,
                total=Decimal("56.78"),
                detail="余额可用",
            ),
        ),
        fetched_at=100.0,
    )


def _bridge():
    return BridgeInfo(
        base_url="http://127.0.0.1:43123",
        token="random-test-token",
        close=lambda: None,
    )


def _evaluate(expression, before=""):
    engine = QJSEngine()
    harness = r"""
var __rootHost = null;
var __appendCount = 0;
var __rootRemoved = false;
var __shadowMode = null;
var __keyHandler = null;
var __prevented = false;
var __intervalCleared = false;
var __refreshPayload = null;
var __quitPayload = null;
var __fetchCalled = false;
var __pointerCaptured = false;
var __timeouts = [];
var __nextTimeoutId = 1;
var __composerNodes = [];
var __sidebarNodes = [];
var __intervals = [];
var __nodes = {};
var __allNodes = [];
function __makeNode(tagName) {
    var classSet = {};
    var node = {
        tagName: tagName,
        id: "",
        textContent: "",
        value: "",
        style: {},
        dataset: {},
        children: [],
        listeners: {},
        classList: {
            add: function(name) { classSet[name] = true; },
            remove: function(name) { delete classSet[name]; },
            contains: function(name) { return classSet[name] === true; },
            toggle: function(name) {
                if (classSet[name]) {
                    delete classSet[name];
                    return false;
                }
                classSet[name] = true;
                return true;
            }
        },
        setAttribute: function(name, value) { this[name] = value; },
        getAttribute: function(name) { return this[name] || null; },
        removeAttribute: function(name) { delete this[name]; },
        appendChild: function(child) {
            this.children.push(child);
            if (child.id) __nodes[child.id] = child;
            return child;
        },
        addEventListener: function(name, handler) { this.listeners[name] = handler; },
        getBoundingClientRect: function() {
            return { left: 0, top: 0, right: 278, bottom: 200 };
        },
        remove: function() {
            if (this === __rootHost) {
                __rootHost = null;
                __rootRemoved = true;
                if (window.__codexBalanceOverlayCleanup) {
                    window.__codexBalanceOverlayCleanup();
                }
            }
        },
        attachShadow: function(options) {
            __shadowMode = options.mode;
            this.shadowRoot = __makeNode("#shadow-root");
            this.shadowRoot.shadow = this;
            return this.shadowRoot;
        },
        querySelector: function() { return this; }
    };
    node.setPointerCapture = function() { __pointerCaptured = true; };
    __allNodes.push(node);
    return node;
}
var document = {
    documentElement: {
        appendChild: function(node) {
            __appendCount += 1;
            __rootHost = node;
            __nodes[node.id] = node;
            return node;
        }
    },
    createElement: __makeNode,
    getElementById: function(id) { return id === "codex-balance-overlay-root" ? __rootHost : (__nodes[id] || null); },
    querySelectorAll: function(selector) {
        var source = null;
        if (selector === '[data-above-composer-conversation-id]') {
            source = __composerNodes;
        } else if (selector === '[data-app-action-sidebar-thread-selected="true"]') {
            source = __sidebarNodes;
        } else {
            return [];
        }
        return source.map(function(item) {
            return {
                getAttribute: function(name) { return item.attrs[name] || null; },
                getBoundingClientRect: function() { return item.rect; },
                style: item.style || {}
            };
        });
    },
    addEventListener: function(name, handler) { if (name === "keydown") __keyHandler = handler; },
    removeEventListener: function() {}
};
var window = {
    addEventListener: function() {},
    removeEventListener: function() {},
    codexBalanceRefresh: function(payload) { __refreshPayload = payload; },
    codexBalanceQuit: function(payload) { __quitPayload = payload; },
    getComputedStyle: function() {
        return { display: "block", visibility: "visible", opacity: "1" };
    }
};
var localStorage = {
    values: {},
    getItem: function(key) { return this.values[key] || null; },
    setItem: function(key, value) { this.values[key] = String(value); },
    removeItem: function(key) { delete this.values[key]; }
};
var fetch = function() {
    __fetchCalled = true;
    return Promise.resolve({ ok: true, json: function() { return Promise.resolve({}); } });
};
var setInterval = function(handler, delay) {
    var item = { id: __nextTimeoutId, handler: handler, delay: delay, cleared: false };
    __nextTimeoutId += 1;
    __intervals.push(item);
    return item.id;
};
var clearInterval = function(id) {
    __intervals.forEach(function(item) {
        if (item.id === id) {
            item.cleared = true;
        }
    });
};
var setTimeout = function(handler, delay) {
    var item = { id: __nextTimeoutId, handler: handler, delay: delay, cleared: false };
    __nextTimeoutId += 1;
    __timeouts.push(item);
    return item.id;
};
var clearTimeout = function(id) {
    __timeouts.forEach(function(item) {
        if (item.id === id) {
            item.cleared = true;
        }
    });
};
var console = { warn: function() {}, error: function() {} };
var innerWidth = 1920;
var innerHeight = 1080;
var __now = 1000;
Date.now = function() { return __now; };
"""
    result = engine.evaluate(harness + "\n" + before + "\n" + expression)
    if result.isError():
        line = result.property("lineNumber").toInt()
        raise AssertionError(f"{result.toString()} (line {line})")
    return engine


def test_payload_contains_bridge_url_and_token():
    expression = build_overlay_expression(ASSETS, _bridge(), _snapshot())

    assert "http://127.0.0.1:43123" in expression
    assert "random-test-token" in expression


def test_payload_has_no_api_keys(monkeypatch):
    for name in ("DEEPSEEK_API_KEY", "TENCENT_SECRET_ID", "TENCENT_SECRET_KEY"):
        monkeypatch.setenv(name, "sentinel-secret-must-not-leak")

    expression = build_overlay_expression(ASSETS, _bridge(), _snapshot())

    assert "sentinel-secret-must-not-leak" not in expression
    assert "DEEPSEEK_API_KEY" not in expression
    assert "TENCENT_SECRET_KEY" not in expression


def test_payload_uses_shadow_dom():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    assert engine.evaluate("__rootHost.id").toString() == "codex-balance-overlay-root"
    assert engine.evaluate("__shadowMode").toString() == "closed"


def test_payload_reuses_existing_root():
    expression = build_overlay_expression(ASSETS, _bridge(), _snapshot())
    engine = _evaluate(expression)
    engine.evaluate(expression)

    assert engine.evaluate("__appendCount").toInt() == 2
    assert engine.evaluate("__rootHost.id").toString() == "codex-balance-overlay-root"
    assert engine.evaluate("Object.keys(__nodes).filter(function(k) { return k === 'codex-balance-overlay-root'; }).length").toInt() == 1


def test_failure_snapshot_renders_placeholder():
    engine = _evaluate(
        build_overlay_expression(ASSETS, _bridge(), _snapshot(ok=False))
    )

    assert engine.evaluate("__nodes['codex-balance-primary'].textContent").toString() == "--"
    assert "密钥无效" in engine.evaluate(
        "__nodes['codex-balance-status'].textContent"
    ).toString()


def test_payload_contains_restore_shortcut():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    engine.evaluate(
        "__keyHandler({ctrlKey:true,altKey:true,shiftKey:true,key:'B',"
        "preventDefault:function(){__prevented=true;}})"
    )

    assert engine.evaluate("__rootRemoved").toBool() is True
    assert engine.evaluate("window.__codexBalanceApplySnapshot === null").toBool() is True
    assert engine.evaluate("__prevented").toBool() is True


def test_refresh_button_uses_cdp_binding_without_host_fetch():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    engine.evaluate(
        "(() => {"
        "const button = __allNodes.find("
        "(node) => node['aria-label'] === '刷新余额');"
        "button.listeners.click();"
        "})()"
    )

    assert engine.evaluate("__refreshPayload").toString() == "manual"
    assert engine.evaluate("__fetchCalled").toBool() is False
    assert engine.evaluate(
        "__allNodes.find(function(node) {"
        "return node['aria-label'] === '刷新余额';"
        "}).classList.contains('refreshing')"
    ).toBool() is True


def test_refresh_timeout_stops_spinner_and_reports_failure():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))
    engine.evaluate(
        "(() => {"
        "const button = __allNodes.find("
        "(node) => node['aria-label'] === '刷新余额');"
        "button.listeners.click();"
        "__timeouts[__timeouts.length - 1].handler();"
        "})()"
    )

    assert engine.evaluate(
        "__allNodes.find(function(node) {"
        "return node['aria-label'] === '刷新余额';"
        "}).classList.contains('refreshing')"
    ).toBool() is False
    assert re.fullmatch(
        r"\d{2}:\d{2}:\d{2} 刷新失败：请求超时",
        engine.evaluate("__nodes['codex-balance-status'].textContent").toString(),
    )


def test_action_pointerdown_does_not_start_card_drag():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    engine.evaluate(
        "(() => {"
        "const header = __allNodes.find("
        "(node) => node.className === 'balance-header');"
        "header.listeners.pointerdown({"
        "button: 0, clientX: 400, clientY: 40, pointerId: 1,"
        "target: {closest: function() { return {}; }}"
        "});"
        "})()"
    )

    assert engine.evaluate("__pointerCaptured").toBool() is False


def test_saved_position_is_clamped_into_visible_viewport():
    engine = _evaluate(
        build_overlay_expression(ASSETS, _bridge(), _snapshot()),
        before=(
            "localStorage.setItem('codex-balance-position', "
            "JSON.stringify({left:'2400px',top:'2000px'}));"
        ),
    )

    left = engine.evaluate("parseFloat(__rootHost.style.left)").toNumber()
    top = engine.evaluate("parseFloat(__rootHost.style.top)").toNumber()

    assert 4 <= left <= 1920 - 282
    assert 4 <= top <= 1080 - 204
    assert engine.evaluate("__rootHost.style.right").toString() == "auto"


def test_rows_show_only_model_and_currency_amount():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    assert engine.evaluate(
        "__allNodes.filter(function(node) {"
        "return node.className === 'balance-detail';"
        "}).length"
    ).toInt() == 0
    assert engine.evaluate(
        "__allNodes.filter(function(node) {"
        "return node.className === 'balance-label';"
        "})[0].textContent"
    ).toString() == "DeepSeek"
    assert engine.evaluate(
        "__allNodes.filter(function(node) {"
        "return node.className === 'balance-amount';"
        "})[0].textContent"
    ).toString() == "¥12.34"


def test_status_starts_with_local_refresh_time():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    status = engine.evaluate(
        "__nodes['codex-balance-status'].textContent"
    ).toString()

    assert re.fullmatch(r"\d{2}:\d{2}:\d{2} 已刷新", status)


def test_collapsed_header_shows_current_model_and_amount():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    engine.evaluate(
        "(() => {"
        "const button = __allNodes.find("
        "(node) => node['aria-label'] === '折叠浮层');"
        "button.listeners.click();"
        "})()"
    )

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "DeepSeek"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "¥12.34"
    assert engine.evaluate(
        "__nodes['codex-balance-card'].classList.contains('collapsed')"
    ).toBool() is True
    assert engine.evaluate(
        "__allNodes.find(function(node) {"
        "return node['aria-label'] === '展开浮层';"
        "}).textContent"
    ).toString() == "−"


def _thread(thread_id, visible=True):
    return {
        "attrs": {"data-above-composer-conversation-id": thread_id},
        "rect": {
            "width": 300 if visible else 0,
            "height": 40 if visible else 0,
            "top": 500 if visible else -10,
            "bottom": 540 if visible else -10,
        },
    }


def _routes():
    return {
        "deepseek-thread": {
            "provider_key": "deepseek",
            "provider_label": "DeepSeek",
            "model_id": "deepseek-flash",
            "display_name": "DeepSeek V4.1 Flash",
        },
        "tencent-thread": {
            "provider_key": "tencent",
            "provider_label": "腾讯云",
            "model_id": "deepseek-flash",
            "display_name": "DeepSeek V4.1 Flash",
        },
        "unknown-thread": {
            "provider_key": None,
            "provider_label": "未知供应商",
            "model_id": "mystery",
            "display_name": "mystery",
        },
    }


def _set_visible_threads(engine, *threads):
    payload = json.dumps(threads, ensure_ascii=False, separators=(",", ":"))
    engine.evaluate(f"__composerNodes = {payload};")


def _set_selected_sidebar_thread(engine, thread_id, visible=True):
    payload = json.dumps(
        {
            "attrs": {
                "data-app-action-sidebar-thread-id": f"local:{thread_id}",
                "data-app-action-sidebar-thread-selected": "true",
            },
            "rect": {
                "width": 200 if visible else 0,
                "height": 30 if visible else 0,
                "top": 200 if visible else -10,
                "bottom": 230 if visible else -10,
            },
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    engine.evaluate(f"__sidebarNodes = [{payload}];")


def test_collapsed_summary_uses_visible_thread_provider():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_visible_threads(
        engine,
        _thread("deepseek-thread", visible=False),
        _thread("tencent-thread", visible=True),
    )
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "¥56.78"


def test_uses_selected_sidebar_thread_for_provider():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_selected_sidebar_thread(engine, "tencent-thread", visible=True)
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"


def test_hidden_composer_thread_does_not_override_active_provider():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_visible_threads(
        engine,
        _thread("deepseek-thread", visible=True),
        _thread("tencent-thread", visible=False),
    )
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "DeepSeek"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "¥12.34"


def test_unknown_thread_route_shows_unknown_provider():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_visible_threads(engine, _thread("unknown-thread", visible=True))
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "未知供应商"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "--"


def test_route_refresh_updates_visible_provider():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_visible_threads(engine, _thread("deepseek-thread", visible=True))
    engine.evaluate("__intervals[__intervals.length - 1].handler()")
    engine.evaluate(
        build_overlay_routes_expression({"deepseek-thread": _routes()["tencent-thread"]})
    )
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"


def test_update_expression_renders_pushed_snapshot():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot(ok=False)))
    update = engine.evaluate(build_overlay_update_expression(_snapshot()))

    assert update.isError() is False, update.toString()
    assert engine.evaluate("__nodes['codex-balance-primary'].textContent").toString() == "¥12.34"
    assert re.fullmatch(
        r"\d{2}:\d{2}:\d{2} 已刷新",
        engine.evaluate("__nodes['codex-balance-status'].textContent").toString(),
    )


def test_removed_overlay_stays_disabled_on_refresh_script():
    manual = build_overlay_expression(
        ASSETS,
        _bridge(),
        _snapshot(),
        clear_disabled=True,
    )
    refresh_script = build_overlay_expression(
        ASSETS,
        _bridge(),
        _snapshot(),
        clear_disabled=False,
    )
    engine = _evaluate(manual)
    engine.evaluate(
        "__keyHandler({ctrlKey:true,altKey:true,shiftKey:true,key:'B',"
        "preventDefault:function(){__prevented=true;}})"
    )

    engine.evaluate(refresh_script)

    assert engine.evaluate("__rootHost === null").toBool() is True
    engine.evaluate(manual)
    assert engine.evaluate("__rootHost.id").toString() == "codex-balance-overlay-root"


def test_client_new_thread_sidebar_falls_back_to_routed_composer():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_selected_sidebar_thread(
        engine,
        "client-new-thread:b450a6c7-11c2-4d50-9343-f3066166fc28",
        visible=True,
    )
    _set_visible_threads(
        engine,
        _thread("deepseek-thread", visible=False),
        _thread("tencent-thread", visible=False),
    )
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "¥56.78"


def test_composer_codex_prefix_matches_route():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_visible_threads(engine, _thread("codex_tencent-thread", visible=True))
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"


def test_missing_visible_thread_keeps_last_route():
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=_routes(),
        )
    )
    _set_visible_threads(engine, _thread("tencent-thread", visible=True))
    engine.evaluate("__intervals[__intervals.length - 1].handler()")
    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"

    _set_selected_sidebar_thread(
        engine, "client-new-thread:no-route-yet", visible=False
    )
    _set_visible_threads(engine)
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "腾讯云"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "¥56.78"


def test_client_new_thread_uses_default_route():
    routes = _routes()
    routes[DEFAULT_ROUTE_KEY] = {
        "provider_key": "tencent",
        "provider_label": "当前供应商",
        "model_id": "hy4-flash",
        "display_name": "hy4-flash（当前路由）",
    }
    engine = _evaluate(
        build_overlay_expression(
            ASSETS,
            _bridge(),
            _snapshot(),
            thread_routes=routes,
        )
    )
    _set_selected_sidebar_thread(
        engine, "client-new-thread:b450a6c7-11c2-4d50-9343-f3066166fc28"
    )
    _set_visible_threads(engine, _thread("deepseek-thread", visible=True))
    engine.evaluate("__intervals[__intervals.length - 1].handler()")

    assert engine.evaluate(
        "__nodes['codex-balance-summary-name'].textContent"
    ).toString() == "当前供应商"
    assert engine.evaluate(
        "__nodes['codex-balance-summary-amount'].textContent"
    ).toString() == "¥56.78"


def test_heartbeat_expression_calls_overlay_heartbeat():
    expression = build_overlay_heartbeat_expression()
    assert "window.__codexBalanceHeartbeat" in expression


def test_heartbeat_refreshes_last_host_time():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    assert engine.evaluate("typeof window.__codexBalanceHeartbeat").toString() == "function"
    engine.evaluate(
        "__now += 40000; window.__codexBalanceHeartbeat(); "
        "__intervals.find(function(item){ return item.delay === 5000; }).handler();"
    )

    assert engine.evaluate("__rootHost === null").toBool() is False


def test_stale_heartbeat_removes_overlay():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    engine.evaluate(
        "__now += 40000; "
        "__intervals.find(function(item){ return item.delay === 5000; }).handler();"
    )

    assert engine.evaluate("__rootHost === null").toBool() is True


def test_close_button_requests_host_quit():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))

    engine.evaluate(
        "(() => {"
        "const button = __allNodes.find(function(node) {"
        "return node['aria-label'] === '退出余额监控';"
        "});"
        "button.listeners.click();"
        "})()"
    )

    assert engine.evaluate("__quitPayload").toString() == "quit"


def test_close_button_reports_missing_quit_channel():
    engine = _evaluate(build_overlay_expression(ASSETS, _bridge(), _snapshot()))
    engine.evaluate("delete window.codexBalanceQuit;")

    engine.evaluate(
        "(() => {"
        "const button = __allNodes.find(function(node) {"
        "return node['aria-label'] === '退出余额监控';"
        "});"
        "button.listeners.click();"
        "})()"
    )

    assert "退出通道不可用" in engine.evaluate(
        "__nodes['codex-balance-status'].textContent"
    ).toString()
