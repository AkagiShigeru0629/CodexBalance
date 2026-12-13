import json
import sqlite3
from pathlib import Path

from codex_balance.routing import (
    DEFAULT_ROUTE_KEY,
    ThreadRoute,
    load_default_route,
    load_thread_routes,
)


def _provider(provider_id, name, models):
    return {
        "id": provider_id,
        "name": name,
        "settings_config": json.dumps(
            {
                "auth": {"api_key": "must-not-be-read"},
                "modelCatalog": {"models": models},
            }
        ),
    }


def _build_catalogs(tmp_path: Path):
    codex_home = tmp_path / ".codex"
    switch_home = tmp_path / ".cc-switch"
    codex_home.mkdir()
    switch_home.mkdir()

    state = sqlite3.connect(codex_home / "state_5.sqlite")
    state.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model TEXT)")
    state.executemany(
        "INSERT INTO threads (id, model) VALUES (?, ?)",
        [
            ("deepseek-thread", "deepseek-flash"),
            ("tencent-thread", "ccs-hunyuan/deepseek-flash"),
            ("mystery-thread", "mystery-model"),
        ],
    )
    state.commit()
    state.close()

    switch = sqlite3.connect(switch_home / "cc-switch.db")
    switch.execute(
        """
        CREATE TABLE providers (
            id TEXT PRIMARY KEY,
            app_type TEXT,
            name TEXT,
            settings_config TEXT
        )
        """
    )
    switch.execute(
        """
        CREATE TABLE proxy_request_logs (
            session_id TEXT,
            model TEXT,
            request_model TEXT,
            provider_id TEXT,
            app_type TEXT,
            created_at INTEGER
        )
        """
    )
    switch.executemany(
        """
        INSERT INTO providers (id, app_type, name, settings_config)
        VALUES (?, 'codex', ?, ?)
        """,
        [
            (
                "deepseek-provider",
                "DeepSeek",
                _provider(
                    "deepseek-provider",
                    "DeepSeek",
                    [
                        {
                            "model": "deepseek-flash",
                            "displayName": "DeepSeek V4.1 Flash",
                        }
                    ],
                )["settings_config"],
            ),
            (
                "tencent-provider",
                "Tencent Hunyuan",
                _provider(
                    "tencent-provider",
                    "Tencent Hunyuan",
                    [
                        {
                            "model": "deepseek-flash",
                            "displayName": "DeepSeek V4.1 Flash",
                        },
                        {"model": "hy4-flash", "displayName": "hy4-flash"},
                    ],
                )["settings_config"],
            ),
        ],
    )
    switch.commit()
    switch.close()

    (switch_home / "live-state.json").write_text(
        json.dumps(
            {
                "apps": {
                    "codex": {
                        "stack": {
                            "keys": {
                                "deepseek": "deepseek-provider",
                                "hunyuan": "tencent-provider",
                            }
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (switch_home / "settings.json").write_text(
        json.dumps({"currentProviderCodex": "deepseek-provider"}),
        encoding="utf-8",
    )
    return codex_home, switch_home


def test_resolves_same_model_by_thread_provider_route(tmp_path):
    codex_home, switch_home = _build_catalogs(tmp_path)

    routes = load_thread_routes(codex_home, switch_home)

    assert routes["deepseek-thread"] == ThreadRoute(
        provider_key="deepseek",
        provider_label="DeepSeek",
        model_id="deepseek-flash",
        display_name="DeepSeek V4.1 Flash",
    )
    assert routes["tencent-thread"] == ThreadRoute(
        provider_key="tencent",
        provider_label="腾讯云",
        model_id="deepseek-flash",
        display_name="DeepSeek V4.1 Flash",
    )


def test_uses_latest_proxy_provider_for_thread(tmp_path):
    codex_home, switch_home = _build_catalogs(tmp_path)
    state = sqlite3.connect(codex_home / "state_5.sqlite")
    state.execute(
        "INSERT INTO threads (id, model) VALUES (?, ?)",
        ("proxy-thread", "deepseek-flash"),
    )
    state.commit()
    state.close()
    switch = sqlite3.connect(switch_home / "cc-switch.db")
    switch.executemany(
        """
        INSERT INTO proxy_request_logs
        (session_id, model, request_model, provider_id, app_type, created_at)
        VALUES (?, 'deepseek-flash', ?, ?, 'codex', ?)
        """,
        [
            (
                "codex_proxy-thread",
                "deepseek-flash",
                "deepseek-provider",
                10,
            ),
            (
                "codex_proxy-thread",
                "ccs-hunyuan/deepseek-flash",
                "tencent-provider",
                20,
            ),
        ],
    )
    switch.commit()
    switch.close()

    route = load_thread_routes(codex_home, switch_home)["proxy-thread"]

    assert route.provider_key == "tencent"
    assert route.provider_label == "腾讯云"


def test_unknown_provider_does_not_fallback_to_deepseek(tmp_path):
    codex_home, switch_home = _build_catalogs(tmp_path)

    route = load_thread_routes(codex_home, switch_home)["mystery-thread"]

    assert route == ThreadRoute(
        provider_key=None,
        provider_label="未知供应商",
        model_id="mystery-model",
        display_name="mystery-model",
    )


def test_missing_databases_returns_empty_routes(tmp_path):
    routes = load_thread_routes(tmp_path / "missing-codex", tmp_path / "missing-switch")

    assert routes == {}


def test_default_route_uses_current_cc_switch_provider(tmp_path):
    _, switch_home = _build_catalogs(tmp_path)

    route = load_default_route(switch_home)

    assert route == ThreadRoute(
        provider_key="deepseek",
        provider_label="DeepSeek",
        model_id="deepseek-flash",
        display_name="当前路由",
    )


def test_default_route_follows_provider_switch(tmp_path):
    _, switch_home = _build_catalogs(tmp_path)
    (switch_home / "settings.json").write_text(
        json.dumps({"currentProviderCodex": "tencent-provider"}),
        encoding="utf-8",
    )

    route = load_default_route(switch_home)

    assert route.provider_key == "tencent"
    assert route.provider_label == "腾讯云"


def test_proxy_provider_without_model_does_not_fallback_to_first_model(tmp_path):
    codex_home, switch_home = _build_catalogs(tmp_path)
    state = sqlite3.connect(codex_home / "state_5.sqlite")
    state.execute(
        "INSERT INTO threads (id, model) VALUES (?, ?)",
        ("mystery-proxy-thread", "mystery-model"),
    )
    state.commit()
    state.close()
    switch = sqlite3.connect(switch_home / "cc-switch.db")
    switch.execute(
        """INSERT INTO proxy_request_logs
           (session_id, model, request_model, provider_id, app_type, created_at)
           VALUES (?, 'mystery-model', 'mystery-model', ?, 'codex', ?)""",
        ("codex_mystery-proxy-thread", "deepseek-provider", 30),
    )
    switch.commit()
    switch.close()

    route = load_thread_routes(codex_home, switch_home)["mystery-proxy-thread"]

    assert route == ThreadRoute(
        provider_key=None,
        provider_label="未知供应商",
        model_id="mystery-model",
        display_name="mystery-model",
    )
    assert DEFAULT_ROUTE_KEY not in load_thread_routes(codex_home, switch_home)


def test_default_route_prefers_latest_proxy_provider(tmp_path):
    _, switch_home = _build_catalogs(tmp_path)
    switch = sqlite3.connect(switch_home / "cc-switch.db")
    switch.execute(
        """INSERT INTO proxy_request_logs
           (session_id, model, request_model, provider_id, app_type, created_at)
           VALUES (?, 'hy4-flash', 'ccs-hunyuan/hy4-flash', ?, 'codex', ?)""",
        ("codex_recent-thread", "tencent-provider", 99),
    )
    switch.commit()
    switch.close()

    route = load_default_route(switch_home)

    assert route.provider_key == "tencent"
    assert route.provider_label == "腾讯云"
