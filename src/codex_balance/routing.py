from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_ROUTE_KEY = "__codex_balance_default__"


@dataclass(frozen=True, slots=True)
class ThreadRoute:
    provider_key: str | None
    provider_label: str
    model_id: str
    display_name: str

    def payload(self) -> dict[str, str | None]:
        return {
            "provider_key": self.provider_key,
            "provider_label": self.provider_label,
            "model_id": self.model_id,
            "display_name": self.display_name,
        }


@dataclass(frozen=True, slots=True)
class _CatalogModel:
    provider_id: str
    provider_name: str
    model_id: str
    display_name: str
    provider_key: str | None
    provider_label: str


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _provider_identity(name: str) -> tuple[str | None, str]:
    normalized = name.casefold()
    if any(part in normalized for part in ("tencent", "hunyuan", "腾讯", "混元")):
        return "tencent", "腾讯云"
    if "deepseek" in normalized:
        return "deepseek", "DeepSeek"
    return None, "未知供应商"


def _open_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=0.5)
    connection.execute("PRAGMA query_only = ON")
    return connection


def _load_providers(switch_home: Path) -> list[_CatalogModel]:
    database = switch_home / "cc-switch.db"
    if not database.is_file():
        return []
    try:
        connection = _open_readonly(database)
    except sqlite3.Error:
        return []
    models: list[_CatalogModel] = []
    try:
        rows = connection.execute(
            """
            SELECT id, name, json_extract(settings_config, '$.modelCatalog')
            FROM providers
            WHERE app_type = 'codex'
            """
        )
        for provider_id, provider_name, catalog_raw in rows:
            try:
                catalog = json.loads(catalog_raw or "{}")
            except (TypeError, json.JSONDecodeError):
                continue
            entries = catalog.get("models") if isinstance(catalog, dict) else None
            if not isinstance(entries, list):
                continue
            provider_key, provider_label = _provider_identity(str(provider_name))
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                model_id = str(entry.get("model") or "").strip()
                if not model_id:
                    continue
                display_name = (
                    str(entry.get("displayName") or model_id).strip() or model_id
                )
                models.append(
                    _CatalogModel(
                        provider_id=str(provider_id),
                        provider_name=str(provider_name),
                        model_id=model_id,
                        display_name=display_name,
                        provider_key=provider_key,
                        provider_label=provider_label,
                    )
                )
    except sqlite3.Error:
        return []
    finally:
        connection.close()
    return models


def _load_thread_models(codex_home: Path) -> dict[str, str]:
    database = codex_home / "state_5.sqlite"
    if not database.is_file():
        return {}
    try:
        connection = _open_readonly(database)
    except sqlite3.Error:
        return {}
    try:
        rows = connection.execute(
            "SELECT id, model FROM threads WHERE model IS NOT NULL"
        )
        return {
            str(thread_id): str(model)
            for thread_id, model in rows
            if thread_id and model
        }
    except sqlite3.Error:
        return {}
    finally:
        connection.close()


def _load_proxy_providers(switch_home: Path) -> dict[str, str]:
    database = switch_home / "cc-switch.db"
    if not database.is_file():
        return {}
    try:
        connection = _open_readonly(database)
    except sqlite3.Error:
        return {}
    latest: dict[str, tuple[int, str]] = {}
    try:
        rows = connection.execute(
            """
            WITH ranked AS (
                SELECT
                    session_id,
                    provider_id,
                    ROW_NUMBER() OVER (
                        PARTITION BY session_id
                        ORDER BY created_at DESC
                    ) AS row_number
                FROM proxy_request_logs
                WHERE app_type = 'codex'
                  AND session_id LIKE 'codex_%'
                  AND provider_id IS NOT NULL
            )
            SELECT session_id, provider_id
            FROM ranked
            WHERE row_number = 1
            """
        )
        for session_id, provider_id in rows:
            text = str(session_id)
            if text.startswith("codex_"):
                latest[text[6:]] = (0, str(provider_id))
    except (sqlite3.Error, TypeError, ValueError):
        return {}
    finally:
        connection.close()
    return {thread_id: provider for thread_id, (_time, provider) in latest.items()}


def _latest_proxy_provider(switch_home: Path) -> str | None:
    database = switch_home / "cc-switch.db"
    if not database.is_file():
        return None
    try:
        connection = _open_readonly(database)
    except sqlite3.Error:
        return None
    try:
        row = connection.execute(
            """
            SELECT provider_id
            FROM proxy_request_logs
            WHERE app_type = 'codex'
              AND session_id LIKE 'codex_%'
              AND provider_id IS NOT NULL
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    return str(row[0]) if row and row[0] else None


def _aggregate_display_names(codex_home: Path) -> dict[str, str]:
    catalog = _read_json(codex_home / "cc-switch-model-catalog.json")
    entries = catalog.get("models")
    if not isinstance(entries, list):
        return {}
    result: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        slug = str(entry.get("slug") or "").strip()
        display_name = str(entry.get("display_name") or "").strip()
        if slug and display_name:
            result[slug] = display_name
    return result


def _stack_keys(switch_home: Path) -> dict[str, str]:
    state = _read_json(switch_home / "live-state.json")
    apps = state.get("apps")
    codex = apps.get("codex") if isinstance(apps, Mapping) else None
    stack = codex.get("stack") if isinstance(codex, Mapping) else None
    keys = stack.get("keys") if isinstance(stack, Mapping) else None
    if not isinstance(keys, Mapping):
        return {}
    return {
        str(key): str(provider_id)
        for key, provider_id in keys.items()
        if key and provider_id
    }


def _current_provider(switch_home: Path) -> str | None:
    settings = _read_json(switch_home / "settings.json")
    value = settings.get("currentProviderCodex")
    return str(value) if value else None


def load_default_route(cc_switch_home: Path | None = None) -> ThreadRoute | None:
    cc_switch_home = cc_switch_home or Path.home() / ".cc-switch"
    provider_id = _latest_proxy_provider(cc_switch_home) or _current_provider(
        cc_switch_home
    )
    if not provider_id:
        return None
    for item in _load_providers(cc_switch_home):
        if item.provider_id == provider_id:
            return ThreadRoute(
                provider_key=item.provider_key,
                provider_label=item.provider_label,
                model_id=item.model_id,
                display_name="当前路由",
            )
    return ThreadRoute(
        provider_key=None,
        provider_label="未知供应商",
        model_id="",
        display_name="当前路由",
    )


def load_thread_routes(
    codex_home: Path | None = None,
    cc_switch_home: Path | None = None,
) -> dict[str, ThreadRoute]:
    codex_home = codex_home or Path.home() / ".codex"
    cc_switch_home = cc_switch_home or Path.home() / ".cc-switch"
    thread_models = _load_thread_models(codex_home)
    catalog_models = _load_providers(cc_switch_home)
    if not thread_models or not catalog_models:
        return {}

    by_provider_model = {
        (item.provider_id, item.model_id): item for item in catalog_models
    }
    provider_models: dict[str, list[_CatalogModel]] = {}
    for item in catalog_models:
        provider_models.setdefault(item.provider_id, []).append(item)

    direct_aliases: dict[str, list[_CatalogModel]] = {}
    prefixed_aliases: dict[str, _CatalogModel] = {}
    provider_keys = _stack_keys(cc_switch_home)
    for key, provider_id in provider_keys.items():
        for item in provider_models.get(provider_id, []):
            prefixed_aliases[f"ccs-{key}/{item.model_id}"] = item
    for item in catalog_models:
        direct_aliases.setdefault(item.model_id, []).append(item)

    proxy_providers = _load_proxy_providers(cc_switch_home)
    current_provider = _current_provider(cc_switch_home)
    aggregate_names = _aggregate_display_names(codex_home)
    routes: dict[str, ThreadRoute] = {}

    for thread_id, model_route in thread_models.items():
        selected: _CatalogModel | None = None
        provider_id = proxy_providers.get(thread_id)
        suffix = model_route.rsplit("/", 1)[-1]
        if provider_id:
            selected = by_provider_model.get((provider_id, suffix))
        if selected is None:
            selected = prefixed_aliases.get(model_route)
        if selected is None:
            matches = direct_aliases.get(model_route, [])
            if len(matches) == 1:
                selected = matches[0]
            elif matches and current_provider:
                selected = next(
                    (
                        item
                        for item in matches
                        if item.provider_id == current_provider
                    ),
                    None,
                )

        if selected is None:
            routes[thread_id] = ThreadRoute(
                provider_key=None,
                provider_label="未知供应商",
                model_id=suffix,
                display_name=aggregate_names.get(model_route, suffix),
            )
            continue

        routes[thread_id] = ThreadRoute(
            provider_key=selected.provider_key,
            provider_label=selected.provider_label,
            model_id=selected.model_id,
            display_name=(
                aggregate_names.get(model_route)
                or selected.display_name
                or selected.model_id
            ),
        )
    return routes
