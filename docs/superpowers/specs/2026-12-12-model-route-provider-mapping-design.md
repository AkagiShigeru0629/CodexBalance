# 模型路由与余额供应商映射设计

## 目标

浮层必须根据当前对话实际使用的模型路由，选择对应云厂商的余额。收起状态只显示供应商和余额，例如 `腾讯云 ¥9.68`。

## 非目标

- 不根据 `hy4`、`DeepSeek` 等模型名称猜测供应商。
- 不读取 API 密钥、Authorization、请求正文或对话正文。
- 不为当前不支持的云厂商虚构余额。

## 数据来源

- Codex DOM：当前可见 composer 的 conversation ID。
- `state_5.sqlite`：thread ID 对应的完整模型路由，例如 `ccs-hunyuan/deepseek-flash`。
- CC Switch 数据库：
  - provider ID、provider 名称。
  - 每个 provider 的 `modelCatalog.models`。
  - 最近代理请求中 `session_id`、`model`、`request_model`、`provider_id`。
- CC Switch `live-state.json`：stack key 与 provider ID 的对应关系，用于解析带 `ccs-<key>/` 前缀的路由。

## 映射规则

1. 当前可见 conversation ID 为 `codex_<thread_id>` 时，优先采用该 session 最新代理请求的 `provider_id`。
2. 没有代理记录时，读取 thread 的 `model`，在 provider 模型目录中按完整路由或 provider 前缀精确匹配。
3. 同一种模型由多个 provider 提供时，以路由前缀或代理 provider ID 区分，不使用显示名称。
4. 无法唯一解析时显示“未知供应商”，余额显示 `--`。

## 展示

- 展开：每个余额框显示供应商名称和金额。
- 收起：显示当前供应商和对应余额，例如 `DeepSeek ¥9.68` 或 `腾讯云 ¥9.68`。
- 模型信息只用于内部路由；用户已明确收起栏无需显示模型名称。

## 隐私边界

数据库查询只选择 thread ID、model、provider ID/name、模型目录和代理路由字段。不读取认证、配置正文、提示词、消息正文或请求内容。
