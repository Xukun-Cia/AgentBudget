# AgentBudget

Ubuntu 上的本机 Agent 额度监视器。窗口和 GNOME 顶栏显示 **C · Cursor API**、**A · Antigravity**、**G · GPT**，每一家都可以单独关掉。

登录态与用量只留在本机；公开仓库只包含工具、测试和使用虚构数据生成的设计预览。

## 界面

| 位置 | 内容 |
|---|---|
| 窗口 | 毛玻璃卡片。每家一个圆环，旁边是重置倒计时、具体重置时刻和已用比例 |
| GNOME 顶栏 | ` C 56%  ·  A 12%  ·  G 4%`（虚构示例，已用比例），缓存值以 `~` 标记 |

圆环和环内数字是**剩余**比例，顶栏是**已用**比例。不显示金额。C 在 Cursor 计费周期结束时重置，A 在 Antigravity 的 Gemini 周窗口结束时重置，G 在 GPT 周额度窗口结束时重置。

**选择跟踪哪几家**：在窗口右键菜单、顶栏菜单或设置里勾选。取消勾选后，卡片和顶栏不再显示它，也不会读取它的登录态或发送请求；重新勾选会立即读取。

每家单独设置警告和严重阈值，判断的是已用比例：正常为绿色，警告为琥珀色，严重为橙红色。顶栏图标取已跟踪各家里最严重的一档。

有深色、浅色两套玻璃，默认深色。左键拖动窗口；右下角两个按钮是刷新和设置；F5 刷新，右键或菜单键打开菜单。默认每 60 秒刷新一次。部分或全部刷新失败时，底部状态会写明，并保留上次成功的时间。

模糊的是窗口下方真实的桌面，只在内存里处理，不写盘。这需要 X11 会话；Wayland 下显示为不带模糊的半透明底板。

![窗口预览（虚构数据）](design/agentbudget-v2.5-preview.png)

[设计说明](design/INK-LEDGER.md)

## 安装与运行

Ubuntu 22.04+、GTK 3、Node.js 12+。Cursor、Antigravity 和 Codex 必须在本机登录。新版 Cursor 和 Antigravity 的登录态放在系统密钥环里，需要 `python3-secretstorage`；解密 Cursor 登录态还需要 `openssl` 或 `python3-pycryptodome`。顶栏模式需要 AppIndicator 扩展（Ubuntu 通常已启用）。

```bash
sudo dpkg -i ./dist/agentbudget_2.5.0_all.deb
agentbudget
```

全新系统若提示缺少依赖，执行 `sudo apt --fix-broken install`。旧版 CursorBudget 包会自动被替换，已有主题和显示偏好继续保留。旧的共用警告阈值会分别套用到三条额度；曾经单独设置的 Codex 阈值留给 GPT，Grok 阈值留给 Antigravity。

从源码运行：

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-cairo nodejs
git clone https://github.com/Xukun-Cia/AgentBudget.git
cd AgentBudget
PYTHONPATH=. python3 -m agentbudget
```

本地构建与测试：

```bash
node tests/run-tests.js
TZ=Asia/Shanghai python3 tests/test_python.py
python3 scripts/render_card_preview.py
./scripts/build-deb.sh
```

构建会先运行隐私检查，输出 `dist/agentbudget_<version>_all.deb`。源码运行优先使用本仓库的取数脚本，避免误读系统安装的旧版脚本。

## 额度来源

**Cursor API**：读取本机 Cursor 登录态。新版登录态是 `cursor-safe-storage` 密文，只用本机密钥环在内存里解密，不写回。然后并行请求官网用量摘要和当前计费周期。周期起止始终作为一对更新，当前有效周期优先。卡片只取 API 已用百分比；Model / auto 额度池不再展示。重置时间用当前计费周期的结束时刻。只有摘要和周期都没有百分比时，才再请求一次连接接口。网络失败时的缓存规则与下面的 Antigravity 相同。

**Antigravity**：读取本机密钥环里的 Antigravity 登录（或 `~/.gemini/antigravity-cli/antigravity-oauth-token`）。访问令牌过期时才向 Google 刷新一次，并只把短时访问令牌缓存在本机；不改写官方登录文件。额度来自 Gemini 周窗口 `gemini-weekly` 的已用比例。网络超时、限流或临时服务故障会重试一次，仍失败时可保留 15 分钟内的有效额度并标为缓存；登录失效不会被缓存掩盖。

**GPT**：读取本机 `~/.codex/auth.json`，直连用量接口，选择主额度组的约七日窗口；重置时间由服务端提供。失败时的缓存规则与 Antigravity 相同。

应用不拉取今日消费事件，也不写今日采样账本；旧版本地账本即使还在也不会读取。已跟踪的额度并行刷新，默认 60 秒一次。这个间隔只重复读取各自的额度摘要。

## 隐私

应用没有云端账号，也不上传数据至第三方服务器。请求仅发往 Cursor、Google 与 OpenAI 自己的服务。

| 数据 | 保存位置 | GitHub / 安装包 |
|---|---|---|
| Cursor 登录态 | 本机 Cursor 的 `state.vscdb` | 不包含 |
| Antigravity 登录态 | 系统密钥环，或 `~/.gemini/antigravity-cli/` | 不包含 |
| Antigravity 短时访问令牌 | `~/.config/agentbudget/antigravity-session.json` | 不包含 |
| GPT 登录态 | 本机 `~/.codex/auth.json` | 不包含 |
| 桌面设置 | `~/.config/agentbudget/config.json` | 不包含 |
| 旧版今日账本 | `~/.config/agentbudget/codex-daily.json` | 不包含，且不再读取 |
| 可选调试记录 | 仓库外的 `~/.config/agentbudget/debug/` | 不包含 |

`lib/status-json.js` 仅输出白名单汇总字段，不输出令牌、邮箱、账号标识或原始事件。窗口不会启用调试落盘；手动设置 `AGENTBUDGET_DEBUG=1` 才会写入递归脱敏的诊断记录，目录权限 `0700`、文件 `0600`。

打包只从源码白名单复制文件。凭据、数据库、环境配置、个人设置、日志、开发代理目录及安装产物均不应进入 Git。设计预览由 `scripts/render_card_preview.py` 的虚构数据生成，不调用真实账号。

## 目录

- `agentbudget/`：GTK / Cairo 窗口、GNOME 顶栏、配置与快照解析。
- `lib/`：Cursor、Antigravity、GPT 数据请求、周期选择、脱敏工具。
- `scripts/`：构建、隐私扫描、虚构数据预览及诊断工具。
- `tests/`：数据边界、周期回归、隐私与界面内容验证。
- `design/`：视觉说明与虚构数据预览。

使用 Cursor、Antigravity 与 ChatGPT 的非公开接口，可能随官方更新失效。本项目与 Cursor、Google、OpenAI 官方无关。

MIT License
