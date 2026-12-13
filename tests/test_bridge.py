import json
import socket
import urllib.error
import urllib.request
from decimal import Decimal
from urllib.parse import urlparse

import pytest

from codex_balance.bridge import BalanceBridge
from codex_balance.models import BalanceSnapshot, ProviderBalance


class StubService:
    def __init__(self):
        self.force_values = []

    def snapshot(self, force=False):
        self.force_values.append(force)
        return BalanceSnapshot(
            active="deepseek",
            raw_provider="custom",
            providers=(
                ProviderBalance(
                    provider="deepseek",
                    label="DeepSeek",
                    ok=True,
                    total=Decimal("12.34"),
                    detail="ok",
                ),
            ),
            fetched_at=100.0,
        )


@pytest.fixture
def bridge():
    service = StubService()
    info = BalanceBridge().start(service)
    try:
        yield service, info
    finally:
        info.close()


def _get(info, path, token=None):
    headers = {"X-Balance-Token": token} if token is not None else {}
    request = urllib.request.Request(info.base_url + path, headers=headers)
    return urllib.request.urlopen(request, timeout=3)


def test_bridge_binds_only_loopback(bridge):
    _, info = bridge
    assert urlparse(info.base_url).hostname == "127.0.0.1"


def test_missing_token_returns_401(bridge):
    _, info = bridge
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(info, "/api/snapshot")
    assert exc.value.code == 401


def test_wrong_token_returns_401(bridge):
    _, info = bridge
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(info, "/api/snapshot", token="wrong")
    assert exc.value.code == 401


def test_non_ascii_token_returns_401(bridge):
    _, info = bridge
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(
            info.base_url + "/api/snapshot?token=%E4%B8%AD",
            timeout=3,
        )
    assert exc.value.code == 401


def test_snapshot_endpoint_returns_json(bridge):
    _, info = bridge
    with _get(info, "/api/snapshot", token=info.token) as response:
        payload = json.loads(response.read())
        assert response.headers["Cache-Control"] == "no-store"
    assert payload["active"] == "deepseek"
    assert payload["providers"][0]["total"] == "12.34"
    assert payload["providers"][0]["ok"] is True


def test_refresh_uses_force_true(bridge):
    service, info = bridge
    request = urllib.request.Request(
        info.base_url + "/api/refresh",
        data=b"{}",
        headers={"X-Balance-Token": info.token},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        assert response.status == 200
    assert service.force_values == [True]


def test_unknown_route_returns_404(bridge):
    _, info = bridge
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(info, "/not-a-route", token=info.token)
    assert exc.value.code == 404


def test_bridge_close_releases_port(bridge):
    _, info = bridge
    port = urlparse(info.base_url).port
    info.close()
    with pytest.raises(OSError):
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            pass
