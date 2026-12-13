from decimal import Decimal

from codex_balance.balance import (
    BalanceService,
    parse_deepseek_payload,
    parse_model_provider,
    parse_tencent_payload,
    resolve_provider,
)


def _success(provider: str, env):
    amount = Decimal("12.34") if provider == "deepseek" else Decimal("56.78")
    return {
        "ok": True,
        "total": amount,
        "currency": "CNY",
        "detail": f"{provider} ok",
    }


def _deepseek_entry(snapshot):
    return next(item for item in snapshot.providers if item.provider == "deepseek")


def test_parse_top_level_provider():
    assert parse_model_provider("deepseek-chat") == "deepseek"
    assert parse_model_provider("hunyuan-turbos-latest") == "tencent"


def test_custom_maps_to_deepseek():
    assert resolve_provider("custom") == "deepseek"
    assert resolve_provider("DEEPSEEK") == "deepseek"
    assert resolve_provider("unknown") is None


def test_zero_is_not_missing():
    service = BalanceService(
        fetcher=lambda provider, env: {
            "ok": True,
            "total": Decimal("0"),
            "currency": "CNY",
            "detail": "zero balance",
        },
        env={},
        clock=lambda: 100.0,
    )

    snapshot = service.snapshot()
    deepseek = _deepseek_entry(snapshot)

    assert deepseek.ok is True
    assert deepseek.total == Decimal("0")
    assert snapshot.fetched_at == 100.0


def test_null_deepseek_amount_is_failure():
    result = parse_deepseek_payload(
        {
            "is_available": True,
            "balance_infos": [
                {"currency": "CNY", "total_balance": None, "granted_balance": "1.00"}
            ],
        }
    )

    assert result.ok is False
    assert result.total is None
    assert "余额字段缺失" in result.error


def test_tencent_cents_convert_to_yuan():
    result = parse_tencent_payload(
        {"Response": {"Balance": 1234, "Currency": "CNY", "RequestId": "req-1"}}
    )

    assert result.ok is True
    assert result.total == Decimal("12.34")
    assert result.currency == "CNY"


def test_business_error_is_failure():
    result = parse_deepseek_payload(
        {"error": {"message": "invalid api key", "code": "auth_error"}}
    )

    assert result.ok is False
    assert result.total is None
    assert "invalid api key" in result.error


def test_failure_is_not_cached():
    now = [100.0]
    calls = []
    attempts = {"deepseek": 0, "tencent": 0}

    def fetcher(provider, env):
        calls.append(provider)
        attempts[provider] += 1
        if attempts[provider] == 1:
            return {
                "ok": False,
                "total": None,
                "currency": "CNY",
                "detail": "",
                "error": "temporary failure",
            }
        return _success(provider, env)

    service = BalanceService(fetcher=fetcher, env={}, clock=lambda: now[0])
    first = service.snapshot()
    now[0] += 10
    second = service.snapshot()
    now[0] += 10
    third = service.snapshot()

    deepseek_calls = [provider for provider in calls if provider == "deepseek"]
    assert len(deepseek_calls) == 2
    assert _deepseek_entry(first).ok is False
    assert _deepseek_entry(second).ok is True
    assert _deepseek_entry(third).ok is True
    assert _deepseek_entry(third).cached is True


def test_force_bypasses_cache():
    now = [100.0]
    calls = []

    def fetcher(provider, env):
        calls.append(provider)
        return _success(provider, env)

    service = BalanceService(fetcher=fetcher, env={}, clock=lambda: now[0])
    service.snapshot()
    now[0] += 10
    service.snapshot()
    now[0] += 10
    service.snapshot(force=True)

    deepseek_calls = [provider for provider in calls if provider == "deepseek"]
    assert len(deepseek_calls) == 2
