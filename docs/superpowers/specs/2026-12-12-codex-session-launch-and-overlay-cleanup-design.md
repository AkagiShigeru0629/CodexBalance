# Codex 会话启动余额监控与浮窗自清理设计

## 意图

解决强制结束后旧浮窗残留、Codex 启动时余额监控不跟随这两个原因。用户要求不绑 Windows 开机启动，不要常驻看守进程；手动关闭余额监控后，同一轮 Codex 的新对话不能重新拉起它。

## 目标与非目标

目标：Codex 主程序新一轮生命周期里只自动启动余额监控一次；手动关闭后同一轮 Codex 不再启动；Codex 重开后可再启动一次；监控失联时页面浮窗自清理；不读取对话正文、密钥、认证头或请求内容。

非目标：不做 Windows 启动文件夹、注册表 Run 项或任务计划；不做常驻 Codex 看守进程；不覆盖“打开窗口但不开始/恢复会话”的场景；不违背用户手动退出决定。

## 已查明的约束

- Codex 官方 Hooks 支持 `SessionStart`，来源有 `startup`、`resume`、`clear`、`compact`、`fork`，但没有“应用进程启动”钩子。
- `SessionStart` 可执行 Windows 命令；非托管钩子需用户在 Codex 中通过 `/hooks` 审查并信任。
- 余额监控已有单实例锁，重复实例会退出。
- 控制器每 10 秒做 CDP 健康检查；浮层已有 `cleanup()` 和 `window.__codexBalanceOverlayCleanup`。

## Approaches

方案 A：Windows 登录自启看守器。能覆盖“只开窗口不聊天”，但绑系统启动且多一个进程，用户认为太重，放弃。

方案 B：每次会话启动直接拉起监控。实现简单，但手动关闭后新对话会重新打开，违背本意，放弃。

方案 C：会话钩子里按 Codex 主进程指纹判断（选用）。只有 Codex 主程序指纹变化时才启动监控；指纹不变说明只是同一轮 Codex 的新对话，不动作。满足不绑 Windows、不常驻看守、尊重手动关闭三个要求。

## 设计

### 余额监控新增命令行模式

- `--session-start`：由 Codex 钩子调用。检查 Codex 主进程指纹和本地标记；只有指纹变化时才启动余额监控本体。不能确定主进程时静默退出 0。
- `--install-codex-hook` / `--remove-codex-hook`：在用户级 `~/.codex/hooks.json` 中合并或删除本项目的 `SessionStart` 钩子；不覆盖已有 hook，卸载只删本项目条目。

Codex 主程序指纹使用承载 Codex 界面的主进程，优先带本机调试端口的进程，按 `PID + 进程创建时间` 生成。不能用每次对话的 `codex.exe` 子进程，否则新对话会被误判为 Codex 重启。

本地标记写入 `%LOCALAPPDATA%\CodexBalance\session-start-state.json`，原子写入；文件损坏时按“无法确定”处理，不启动监控。

`--session-start` 判断顺序：找不到主进程则退出 0；指纹相同则退出 0；指纹不同或无标记则写新标记；监控已运行则退出 0；否则隐藏窗口启动 `CodexBalance.exe` 本体并退出 0。

### Codex 钩子配置

在用户级 `~/.codex/hooks.json` 写入 `SessionStart`：matcher 同时匹配 `startup` 和 `resume`，因为冷启动恢复会话可能表现为 `resume`；Windows 命令调用固定安装路径下的 `CodexBalance.exe --session-start`；命令快速返回，启动本体使用分离进程；安装后提示用户用 `/hooks` 审查并信任。

### 浮窗心跳自清理

控制器侧：现有 10 秒健康检查表达式改为调用页面心跳函数 `window.__codexBalanceHeartbeat()`；快照和路由推送也刷新页面最近收到宿主消息的时间。

页面侧：初始化 `lastHostSeenAt = Date.now()`；注册心跳函数；新增 5 秒巡检定时器，超过 30 秒没有心跳就执行 `cleanup()` 并移除根节点；`cleanup()` 同时清掉心跳函数和巡检定时器。正常退出仍由 `controller.stop()` 立即清理 DOM。

## 验证

会话启动测试覆盖同一指纹不启动、指纹变化启动、无主进程不启动、已运行不重复启动；钩子配置测试覆盖安装合并已有 hooks、卸载只删本项目；浮层测试覆盖心跳刷新、超时清理、清理后旧全局函数失效；控制器测试覆盖健康检查含心跳调用；全套通过后重建发布包并运行 `--smoke-test`。

## 交付边界

实际写入 `~/.codex/hooks.json` 属于 Codex 用户配置变更，执行前需再次说明路径和内容并取得确认；用户需要在 Codex 中用 `/hooks` 完成信任。
