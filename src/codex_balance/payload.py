from __future__ import annotations

import json
from pathlib import Path

from .bridge import BridgeInfo, snapshot_payload
from .models import BalanceSnapshot


def _json_for_javascript(value: object) -> str:
    serialized = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return (
        serialized.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def build_overlay_expression(
    assets_root: Path,
    bridge: BridgeInfo,
    snapshot: BalanceSnapshot,
    *,
    clear_disabled: bool = True,
    thread_routes: dict[str, dict[str, object]] | None = None,
) -> str:
    assets_root = Path(assets_root)
    script = (assets_root / "overlay.js").read_text(encoding="utf-8")
    css = (assets_root / "overlay.css").read_text(encoding="utf-8")
    config = {
        "bridgeUrl": bridge.base_url,
        "token": bridge.token,
        "css": css,
        "initialSnapshot": snapshot_payload(snapshot),
        "clearDisabled": bool(clear_disabled),
        "threadRoutes": thread_routes or {},
    }
    return script.replace("__CODEX_BALANCE_CONFIG__", _json_for_javascript(config))


def build_overlay_update_expression(snapshot: BalanceSnapshot) -> str:
    payload = _json_for_javascript(snapshot_payload(snapshot))
    return (
        "if (typeof window.__codexBalanceApplySnapshot === 'function') {"
        f"window.__codexBalanceApplySnapshot({payload});"
        "}"
    )


def build_overlay_heartbeat_expression() -> str:
    return (
        "if (typeof window.__codexBalanceHeartbeat === 'function') {"
        "window.__codexBalanceHeartbeat();"
        "}"
    )


def build_overlay_routes_expression(
    routes: dict[str, dict[str, object]],
) -> str:
    payload = _json_for_javascript(routes)
    return (
        "if (typeof window.__codexBalanceApplyRoutes === 'function') {"
        f"window.__codexBalanceApplyRoutes({payload});"
        "}"
    )
