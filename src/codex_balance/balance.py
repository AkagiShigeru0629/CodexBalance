from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .models import BalanceSnapshot, ProviderBalance

CACHE_SECONDS = 180.0
HTTP_TIMEOUT_SECONDS = 10.0
PROVIDERS = ("deepseek", "tencent")
PROVIDER_LABELS = {"deepseek": "DeepSeek", "tencent": "腾讯云"}


@dataclass(frozen=True, slots=True)
class ProviderFetch:
    ok: bool
    total: Decimal | None
    currency: str
    detail: str = ""
    error: str = ""


Env = Mapping[str, str]
Fetcher = Callable[[str, Env], ProviderFetch | Mapping[str, Any]]
Clock = Callable[[], float]


def parse_model_provider(text: str) -> str | None:
    value = text.strip().lower()
    if "deepseek" in value:
        return "deepseek"
    if "tencent" in value or "hunyuan" in value:
        return "tencent"
    return None


def resolve_provider(raw_name: str | None) -> str | None:
    if not raw_name:
        return None
    value = raw_name.strip().lower()
    if value in {"custom", "deepseek"}:
        return "deepseek"
    if value in {"tencent", "tencentcloud", "hunyuan"}:
        return "tencent"
    return parse_model_provider(value)


def _amount(value: object, *, divisor: Decimal = Decimal(1)) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip()) / divisor
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _business_error(payload: Mapping[str, Any]) -> str | None:
    error = payload.get("error")
    if isinstance(error, Mapping):
        message = error.get("message") or error.get("code")
        return str(message) if message else "接口返回业务错误"
    response = payload.get("Response")
    if isinstance(response, Mapping) and isinstance(response.get("Error"), Mapping):
        detail = response["Error"]
        message = detail.get("Message") or detail.get("Code")
        return str(message) if message else "腾讯云接口返回业务错误"
    return None


def parse_deepseek_payload(payload: Mapping[str, Any]) -> ProviderFetch:
    error = _business_error(payload)
    if error:
        return ProviderFetch(False, None, "CNY", error=error)

    entries = payload.get("balance_infos")
    if not isinstance(entries, list) or not entries:
        return ProviderFetch(False, None, "CNY", error="余额响应缺少 balance_infos")

    entry = next(
        (
            item
            for item in entries
            if isinstance(item, Mapping) and item.get("currency") == "CNY"
        ),
        entries[0] if isinstance(entries[0], Mapping) else None,
    )
    if not isinstance(entry, Mapping):
        return ProviderFetch(False, None, "CNY", error="DeepSeek 余额条目格式错误")

    total = _amount(entry.get("total_balance"))
    if total is None:
        return ProviderFetch(False, None, "CNY", error="DeepSeek 余额字段缺失或无效")

    granted = _amount(entry.get("granted_balance"))
    topped_up = _amount(entry.get("topped_up_balance"))
    detail_parts = []
    if topped_up is not None:
        detail_parts.append(f"充值余额 ¥{topped_up:.2f}")
    if granted is not None:
        detail_parts.append(f"赠送余额 ¥{granted:.2f}")
    if payload.get("is_available") is False:
        detail_parts.append("账户当前不可用")

    return ProviderFetch(
        True,
        total,
        str(entry.get("currency") or "CNY"),
        "；".join(detail_parts) or "DeepSeek 余额可用",
    )


def parse_tencent_payload(payload: Mapping[str, Any]) -> ProviderFetch:
    error = _business_error(payload)
    if error:
        return ProviderFetch(False, None, "CNY", error=error)

    response = payload.get("Response")
    if not isinstance(response, Mapping):
        return ProviderFetch(False, None, "CNY", error="腾讯云余额响应格式错误")

    total = _amount(response.get("Balance"), divisor=Decimal(100))
    if total is None:
        return ProviderFetch(False, None, "CNY", error="腾讯云余额字段缺失或无效")

    currency = str(response.get("Currency") or "CNY").upper()
    request_id = response.get("RequestId")
    detail = f"请求编号 {request_id}" if request_id else "腾讯云余额可用"
    return ProviderFetch(True, total, currency, detail)


def _read_json(url: str, *, method: str = "GET", data: bytes | None = None, headers=None):
    request_headers = {
        "Accept": "application/json",
        "User-Agent": "CodexBalance/0.1",
        **(headers or {}),
    }
    request = Request(url, data=data, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            raw = response.read()
    except HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = {"error": {"message": f"HTTP {exc.code}"}}
        raise _HttpPayloadError(payload) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"网络请求失败：{exc}") from exc

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("余额接口返回了非 JSON 数据") from exc
    if not isinstance(payload, Mapping):
        raise RuntimeError("余额接口返回格式错误")
    return payload


class _HttpPayloadError(RuntimeError):
    def __init__(self, payload: Mapping[str, Any]) -> None:
        super().__init__("余额接口返回 HTTP 错误")
        self.payload = payload


def _fetch_deepseek(env: Env) -> ProviderFetch:
    api_key = env.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        return ProviderFetch(False, None, "CNY", error="未配置 DEEPSEEK_API_KEY")
    try:
        payload = _read_json(
            "https://api.deepseek.com/user/balance",
            headers={"Authorization": f"Bearer {api_key}"},
        )
    except _HttpPayloadError as exc:
        return parse_deepseek_payload(exc.payload)
    except RuntimeError as exc:
        return ProviderFetch(False, None, "CNY", error=str(exc))
    return parse_deepseek_payload(payload)


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _fetch_tencent(env: Env, *, clock: Clock = time.time) -> ProviderFetch:
    secret_id = env.get("TENCENT_SECRET_ID", "").strip()
    secret_key = env.get("TENCENT_SECRET_KEY", "").strip()
    if not secret_id or not secret_key:
        return ProviderFetch(
            False,
            None,
            "CNY",
            error="未完整配置 TENCENT_SECRET_ID 和 TENCENT_SECRET_KEY",
        )

    host = "billing.tencentcloudapi.com"
    service = "billing"
    action = "DescribeAccountBalance"
    version = "2018-07-09"
    timestamp = int(clock())
    date = datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%d")
    body = b"{}"
    content_type = "application/json; charset=utf-8"
    canonical_headers = f"content-type:{content_type}\nhost:{host}\n"
    signed_headers = "content-type;host"
    canonical_request = (
        f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n"
        f"{hashlib.sha256(body).hexdigest()}"
    )
    scope = f"{date}/{service}/tc3_request"
    string_to_sign = (
        "TC3-HMAC-SHA256\n"
        f"{timestamp}\n"
        f"{scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    secret_date = _hmac_sha256(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = _hmac_sha256(secret_date, service)
    secret_signing = _hmac_sha256(secret_service, "tc3_request")
    signature = hmac.new(
        secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    authorization = (
        "TC3-HMAC-SHA256 "
        f"Credential={secret_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Authorization": authorization,
        "Content-Type": content_type,
        "Host": host,
        "X-TC-Action": action,
        "X-TC-Version": version,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Region": "ap-guangzhou",
    }
    try:
        payload = _read_json(
            f"https://{host}",
            method="POST",
            data=body,
            headers=headers,
        )
    except _HttpPayloadError as exc:
        return parse_tencent_payload(exc.payload)
    except RuntimeError as exc:
        return ProviderFetch(False, None, "CNY", error=str(exc))
    return parse_tencent_payload(payload)


def fetch_provider(provider: str, env: Env) -> ProviderFetch:
    if provider == "deepseek":
        return _fetch_deepseek(env)
    if provider == "tencent":
        return _fetch_tencent(env)
    raise ValueError(f"unsupported provider: {provider}")


class BalanceService:
    def __init__(
        self,
        *,
        fetcher: Fetcher = fetch_provider,
        env: Env | None = None,
        clock: Clock = time.time,
    ) -> None:
        self._fetcher = fetcher
        self._env = os.environ if env is None else env
        self._clock = clock
        self._cache: dict[str, ProviderBalance] = {}
        self._cache_time: dict[str, float] = {}

    def _active_provider(self) -> tuple[str | None, str | None]:
        for key in ("CODEX_BALANCE_PROVIDER", "CODEX_MODEL", "OPENAI_MODEL"):
            raw = self._env.get(key)
            resolved = resolve_provider(raw)
            if resolved:
                return resolved, raw
        return None, None

    def _safe_error(self, error: object) -> str:
        text = str(error or "余额查询失败")
        for key in ("DEEPSEEK_API_KEY", "TENCENT_SECRET_ID", "TENCENT_SECRET_KEY"):
            secret = self._env.get(key)
            if secret:
                text = text.replace(secret, "[已隐藏]")
        return text[:240]

    def _normalize_fetch(
        self, provider: str, result: ProviderFetch | Mapping[str, Any]
    ) -> ProviderFetch:
        if isinstance(result, ProviderFetch):
            return result
        total = result.get("total")
        try:
            normalized_total = None if total is None else Decimal(str(total))
        except (InvalidOperation, ValueError):
            normalized_total = None
        return ProviderFetch(
            bool(result.get("ok")) and normalized_total is not None,
            normalized_total,
            str(result.get("currency") or "CNY"),
            str(result.get("detail") or ""),
            str(result.get("error") or ""),
        )

    def _load_provider(self, provider: str, now: float, force: bool) -> ProviderBalance:
        cached = self._cache.get(provider)
        cached_at = self._cache_time.get(provider, 0.0)
        age = max(0.0, now - cached_at)
        if not force and cached is not None and age < CACHE_SECONDS:
            return replace(cached, cached=True, age_seconds=age)

        try:
            result = self._normalize_fetch(provider, self._fetcher(provider, self._env))
        except Exception as exc:
            result = ProviderFetch(False, None, "CNY", error=self._safe_error(exc))

        balance = ProviderBalance(
            provider=provider,
            label=PROVIDER_LABELS[provider],
            ok=result.ok and result.total is not None,
            total=result.total if result.ok else None,
            currency=result.currency or "CNY",
            detail=result.detail,
            error="" if result.ok else self._safe_error(result.error),
        )
        if balance.ok:
            self._cache[provider] = balance
            self._cache_time[provider] = now
            return balance

        self._cache.pop(provider, None)
        self._cache_time.pop(provider, None)
        return balance

    def snapshot(self, force: bool = False) -> BalanceSnapshot:
        now = float(self._clock())
        active, raw_provider = self._active_provider()
        providers = tuple(
            self._load_provider(provider, now, force) for provider in PROVIDERS
        )
        cached_providers = [item for item in providers if item.cached]
        successful_times = [
            self._cache_time.get(item.provider, now)
            for item in providers
            if item.provider in self._cache_time
        ]
        return BalanceSnapshot(
            active=active,
            raw_provider=raw_provider,
            providers=providers,
            cached=bool(cached_providers),
            age_seconds=max(
                (item.age_seconds for item in cached_providers), default=0.0
            ),
            fetched_at=max(successful_times, default=now),
        )
