# Codex Balance

Codex Balance 是一个非官方的 Windows 小工具，通过本机 CDP（Chrome DevTools Protocol，Chrome 调试协议）向 Codex 页面注入余额浮层。它适合希望在使用 Codex 时持续查看 DeepSeek 和腾讯云余额的用户。

## 平台与兼容性

- 仅支持 Windows 10 和 Windows 11 x64。
- 需要 Microsoft Store 版 Codex。
- 不支持 macOS、Linux、ARM64 或网页版 Codex。
- 页面注入依赖 Codex 当前 Electron 页面结构。Codex 升级后调试参数、页面地址或 CDP 行为可能变化，届时工具可能需要更新适配。
- 本项目不是 OpenAI 官方项目。

## 功能

- 启动 Codex 或附着到已开启本机调试端口的 Codex。
- 通过 Codex 对话安装时，由 Codex 先询问绑定官方 Codex 还是其他启动器；
  其他启动器支持 `.exe` 和 `.lnk`。
- 绑定快捷方式后，先启动用户选择的启动器，等 Codex 就绪后再注入余额浮层。
- 托盘菜单支持恢复原快捷方式。
- 在 Codex 主页面内显示 DeepSeek 和腾讯云余额。
- 拖动、折叠、手动刷新，以及每 60 秒自动刷新；刷新由主程序通过现有 CDP 连接推送，兼容 Store 版 Codex 的应用容器网络隔离。
- 模型框只显示供应商和余额；收起后紧凑显示当前供应商与余额，刷新状态显示为本机时间 `HH:mm:ss 已刷新`。
- 当检测到 CC Switch 路由配置时，按当前对话的真实模型路由选择供应商；收起栏只显示供应商和余额，同一模型由不同云厂商提供时不会混淆。
- 页面刷新或 CDP 重连后自动重新注入，并始终只保留一个浮层根节点。
- 查询失败时显示 `--` 和原因，绝不把失败金额显示为 `0`。
- 按 `Ctrl+Alt+Shift+B` 立即移除浮层。

## 安全与隐私

- 余额请求在本机进程中完成，页面只收到余额结果，不接触 API 密钥。
- 密钥只从以下环境变量读取：
  - `DEEPSEEK_API_KEY`
  - `TENCENT_SECRET_ID`
  - `TENCENT_SECRET_KEY`
- 浮层不依赖 Codex 页面访问本机 HTTP 服务；余额查询和定时刷新保留在独立进程中，再通过回环 CDP 推送脱敏后的余额快照。
- CDP 只接受 `127.0.0.1` 的 IPv4 回环 WebSocket 地址。
- 日志、页面和发布文件不包含密钥、完整授权头或令牌。
- 工具不会修改 Microsoft Store 版 Codex 安装目录。
- 只有在用户明确确认后，才会备份并接管用户选择的 `.lnk`；解除绑定时可恢复。

## 配置环境变量

在 PowerShell 中为当前用户设置：

```powershell
[Environment]::SetEnvironmentVariable("DEEPSEEK_API_KEY", "你的 DeepSeek API Key", "User")
[Environment]::SetEnvironmentVariable("TENCENT_SECRET_ID", "你的腾讯云 SecretId", "User")
[Environment]::SetEnvironmentVariable("TENCENT_SECRET_KEY", "你的腾讯云 SecretKey", "User")
```

设置后重新登录 Windows，或重新启动启动器。腾讯云查询需要账户具备 `billing:DescribeAccountBalance` 权限。DeepSeek 使用 `/user/balance` 接口。

可选设置 `CODEX_BALANCE_PROVIDER` 或 `CODEX_MODEL` 来标记当前模型；`custom` 会映射为 DeepSeek。

## 快速启动

普通用户从 GitHub Release 下载 `CodexBalance-win-x64.zip` 后，按以下顺序操作：

1. 将 ZIP 解压到一个可写目录。解压后可直接看到
   `CodexBalanceOverlay.exe` 和 `_internal`，不要只复制 EXE。
2. 按上一节设置三个环境变量，然后重新登录 Windows。
3. 在同一台电脑的 Codex 对话中要求安装并绑定 Codex Balance。
   安装代理必须先询问使用“官方 Codex”还是“其他启动器”。
4. 选择其他启动器时，提供荣耀启动器等启动器的 `.exe` 或 `.lnk` 路径。
   如果选择 `.lnk`，必须明确同意后才能备份并接管该快捷方式。
5. 绑定完成后，完全退出 Codex，再双击原来已接管的快捷方式。

正常顺序为：

```text
点击已接管快捷方式 → 用户选择的启动器 → Codex → 余额浮层
```

不要先打开官方 Codex。已经打开的官方实例通常没有回环调试端口，
Codex Balance 无法向其中注入浮层。

从源码构建时，可执行文件位于：

```text
dist\CodexBalanceRuntime\CodexBalanceOverlay.exe
```

## 使用

### Codex 对话安装与绑定

安装代理在运行任何绑定命令前，必须先向用户询问：

> 您平时怎样启动 Codex？
> 1. 官方 Codex
> 2. 其他启动器

选择“其他启动器”时，继续要求用户提供启动器的 `.exe` 或 `.lnk` 路径。
如果用户提供 `.lnk`，还要单独询问是否备份并接管该快捷方式。

在源码目录完成构建后，根据用户选择运行：

```powershell
# 官方 Codex
.\dist\CodexBalanceRuntime\CodexBalanceOverlay.exe --bind-official

# 其他启动器：.exe 或 .lnk
.\dist\CodexBalanceRuntime\CodexBalanceOverlay.exe --bind-launcher "完整的启动器路径"

# 用户明确同意备份并接管 .lnk 后
.\dist\CodexBalanceRuntime\CodexBalanceOverlay.exe --adopt-shortcut "完整的 .lnk 路径"

# 恢复被接管的快捷方式
.\dist\CodexBalanceRuntime\CodexBalanceOverlay.exe --restore-shortcut
```

绑定命令不会启动图形界面。结果写入：

`%LOCALAPPDATA%\CodexBalance\binding-command-result.json`

安装代理应读取 `ok` 和 `message` 字段；成功返回码为 `0`，失败为 `1`。

### 从发布包运行

1. 解压 `CodexBalance-win-x64.zip`。
2. 确保环境变量已经设置。
3. 先按上一节通过 Codex 对话完成启动器绑定。
4. 之后点击已接管的快捷方式时，先启动您选择的启动器，Codex 就绪后再显示
   余额浮层。

第三方启动器通过 Windows Shell 打开，与在资源管理器中双击启动保持一致。
启动绑定过程写入
`%LOCALAPPDATA%\CodexBalance\logs\runtime.log`；日志不包含余额、认证信息
或聊天内容。

配置保存在
`%LOCALAPPDATA%\CodexBalance\launcher-binding.json`，快捷方式备份保存在
`%LOCALAPPDATA%\CodexBalance\shortcuts`。

程序不会在首次运行时弹出绑定向导。未绑定时，托盘会显示“请通过 Codex
对话完成绑定”。

### Codex 已运行但没有调试端口

所选启动器可能只会聚焦已经打开的 Codex。如果该实例没有开启本机调试端口，
工具会显示错误并保留 Codex 运行，不会自动结束或重启它。请先关闭 Codex，
再通过已绑定的启动器重新打开。

### 移除与重新注入

- 在 Codex 页面按 `Ctrl+Alt+Shift+B` 移除浮层。
- 从系统托盘菜单选择“注入余额浮层”或“重新连接”可再次注入。
- “恢复原快捷方式”会用备份恢复被接管的 `.lnk`，并清除当前绑定。
- 关闭 Codex 后，浮层数据服务会随 Codex Balance 托盘程序退出而释放。

- 浮层右上角的 `×` 可直接正常退出余额监控；同一轮 Codex 里新开对话不会再自动拉起。

## 跟随 Codex 会话启动

CodexBalance 可以通过 Codex 的 `SessionStart` 钩子，在 Codex 主程序重新打开后自动启动一次余额监控：

```powershell
.\dist\CodexBalanceRuntime\CodexBalanceOverlay.exe --install-codex-hook
```

安装命令会合并写入 `~\.codex\hooks.json`，不会覆盖已有 hook。安装后需要在 Codex 中运行 `/hooks` 审查并信任该命令。

移除钩子：

```powershell
.\dist\CodexBalanceRuntime\CodexBalanceOverlay.exe --remove-codex-hook
```

`--session-start` 是钩子内部使用的模式，不需要手动运行。它会按 Codex 主进程指纹判断：只有 Codex 重新打开后才启动余额监控一次；同一轮 Codex 中手动退出余额监控后，新对话不会重新拉起它。只打开 Codex 窗口但不开始或恢复会话时，不会触发。快捷方式绑定是主要入口，钩子保留为可选兼容方式。

## 创建快捷方式

发布包默认不自动创建新的桌面快捷方式。如需额外创建独立的
`Codex Balance.lnk`，可运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1
```

脚本只创建名为 `Codex Balance.lnk` 的新快捷方式。接管其他快捷方式必须在
Codex 对话中取得用户确认，再运行 `--adopt-shortcut`。

## 卸载

1. 从托盘菜单选择“退出”。
2. 如曾接管“Codex 荣耀启动”等快捷方式，先从托盘选择“恢复原快捷方式”。
3. 删除解压后的 CodexBalance 目录和可选的 `Codex Balance.lnk`。
4. 如需移除凭据，删除前述三个用户环境变量。
5. 项目不在注册表安装服务，也不修改 Store 版 Codex 安装文件。

## 当前存在的问题与限制

- 可以绑定任意 `.exe` 或 `.lnk` 启动器，但该启动器最终必须让 Codex 开启
  `127.0.0.1` 回环调试端口；否则无法注入余额浮层。
- Codex 必须由已绑定的启动器重新打开。复用已经运行且没有调试端口的
  Codex 时，工具会显示错误，不会自动结束或重启 Codex。
- Windows 任务管理器“进程”页可能沿用已绑定启动器的应用分组图标。
  例如通过“Codex 荣耀启动”启动时，`CodexBalanceOverlay.exe` 在“进程”页
  可能显示金色荣耀图标；切到“详细信息”页可看到程序自身的蓝色钱币图标。
  这是 Windows 按启动入口分组造成的已知显示限制，不影响余额浮层运行。
- 部分 Codex 对话文件隔离环境可能与普通桌面程序看到不同的
  `%LOCALAPPDATA%` 文件视图。若命令行显示绑定成功、但桌面启动时提示未绑定，
  需要在普通桌面会话中重新执行绑定，或确认
  `%LOCALAPPDATA%\CodexBalance\launcher-binding.json` 对桌面程序可见。
- 多个主页面同时匹配时，工具会拒绝注入，避免向菜单、弹窗或辅助窗口写入浮层。
- Codex 调试端口出现后，主页面可能还需要数秒才能创建。工具最多等待约
  15 秒，期间界面可能暂时没有浮层。
- GitHub 预构建包包含 Python、Qt 和 WebSocket 运行库，体积通常约为数百 MB。
- 未经公开承诺的 Codex 页面注入能力可能在后续版本失效。

## SmartScreen 提示

预构建 EXE 未进行商业代码签名。Windows SmartScreen 可能显示“Windows 已保护你的电脑”。请自行核对发布来源和文件哈希；如果无法接受该风险，请从源码构建并在本地运行。

这是代码签名与信誉机制的正常提示，不代表程序会自动获得安全认证。

## 从源码运行

需要 Python 3.11 或更高版本：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -v
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe -m codex_balance
```

自动化测试使用假余额响应、假进程和假 CDP 套接字，不会读取真实余额、启动真实 Codex 或访问外部调试端口。

## 构建

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

构建脚本先运行测试，再使用 PyInstaller 生成无控制台窗口的 `dist\CodexBalanceRuntime\CodexBalanceOverlay.exe`，执行离屏 smoke test，并生成 `dist\CodexBalance-win-x64.zip`。ZIP 包含 EXE 目录、README、LICENSE 和浮层资源。

## 许可证

本项目使用 MIT License，详见 `LICENSE`。
