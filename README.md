<p align="center"><img src="design/icon.png" width="112" alt="AgentBudget 图标"></p>

<h1 align="center">AgentBudget</h1>

<p align="center">在 Ubuntu 桌面上随时看到 Cursor API、Antigravity 和 GPT 还剩多少额度、什么时候重置。</p>

<p align="center"><a href="https://github.com/Xukun-Cia/AgentBudget/releases/latest">下载安装包</a> · <a href="#安装">安装</a> · <a href="#隐私">隐私</a> · <a href="design/DESIGN.md">设计说明</a></p>

![深色与浅色玻璃卡片](design/hero.png)

<p align="center"><sub>本页图片中的额度均为虚构数据。</sub></p>

## 功能

- **一眼看懂**：每家一个圆环显示剩余比例，旁边是重置倒计时、具体时刻和已用比例。
- **毛玻璃窗口**：模糊的是窗口下方真实的桌面，有深色、浅色两套。
- **GNOME 顶栏模式**：不想要悬浮窗时，把数字收进顶栏。
- **按需跟踪**：没订阅的那家可以关掉。
- **只用本机登录**：直接使用三家官方工具已有的登录态，不用填密钥，也不经过第三方服务器。

### 选择跟踪哪几家

![分别跟踪三家、两家和一家](design/tracking.png)

在右键菜单、顶栏菜单或设置里勾选。关掉的那家不再显示，也不会读取它的登录态或发送请求；重新勾选会立即读取。

### 顶栏

![顶栏的正常、警告和严重状态](design/topbar.png)

C 是 Cursor API，A 是 Antigravity，G 是 GPT。**顶栏显示已用比例，窗口圆环显示剩余比例。** `~` 表示刚才刷新失败，显示的是 15 分钟内的缓存值。

圆环颜色取各家里最严重的一档：绿色正常，琥珀色警告，橙红色严重。

### 设置

<img src="design/settings.png" width="418" alt="设置窗口：大小、缩放、刷新间隔、外观、跟踪与阈值">

每家的警告和严重阈值单独设置，按已用比例判断。

| 操作 | 作用 |
|---|---|
| 左键拖动 | 移动窗口 |
| 右键、菜单键 | 打开菜单：切换窗口 / 顶栏、勾选跟踪、始终置顶 |
| 右下角按钮 | 刷新、设置 |
| F5 | 立即刷新 |

## 安装

需要 Ubuntu 22.04 或更新版本，并在本机登录要跟踪的 Cursor、Antigravity 或 Codex。

从 [Releases](https://github.com/Xukun-Cia/AgentBudget/releases/latest) 下载 `.deb`，然后在下载目录运行：

```bash
sudo apt install ./agentbudget_2.5.0_all.deb
agentbudget
```

- 顶栏模式需要 AppIndicator 扩展，Ubuntu 通常已启用。
- 毛玻璃模糊需要 X11 会话。Wayland 下会显示不带模糊的半透明底板。

从源码运行：

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-cairo python3-secretstorage openssl nodejs
git clone https://github.com/Xukun-Cia/AgentBudget.git
cd AgentBudget
PYTHONPATH=. python3 -m agentbudget
```

## 额度从哪里来

| | 显示的额度 | 登录态来源 |
|---|---|---|
| Cursor API | 当前计费周期的 API 额度 | Cursor 编辑器 |
| Antigravity | Gemini 周额度 | 系统密钥环或 Antigravity CLI |
| GPT | 主额度组的周额度 | `~/.codex/auth.json` |

默认每 60 秒读取一次，可在设置里调整。网络暂时失败时，最多沿用 15 分钟内的数值并标为缓存；登录失效会直接提示。

这些都是非公开接口，可能随官方更新失效。

## 隐私

- 请求只发往 Cursor、Google 和 OpenAI 自己的服务。本项目没有服务器，也没有统计上报。
- 三家的登录态只读取，不改写。
- 本机只保存桌面设置和 Antigravity 的短时访问令牌，位于 `~/.config/agentbudget/`，仅当前用户可读。
- 用于模糊的桌面画面只在内存里处理，不写盘。

## 开发

```bash
node tests/run-tests.js          # 取数与解析
python3 tests/test_python.py     # 设置、刷新逻辑与绘制
python3 scripts/render_docs.py   # 重新生成本页图片，设置截图除外
./scripts/build-deb.sh           # 隐私检查并构建 dist/*.deb
```

| 目录 | 内容 |
|---|---|
| `agentbudget/` | 窗口、玻璃材质、顶栏和设置 |
| `lib/` | 三家的取数与解析 |
| `scripts/` | 构建、隐私检查、图标与文档图片 |
| `tests/` | 自动测试 |
| `design/` | 设计说明与图片 |

## 许可

[MIT](LICENSE)。本项目与 Cursor、Google、OpenAI 无关，各产品名称归各自权利人所有。
