<div align="center">
  <img src="assets/logo.svg" width="84" height="84" alt="Tab Composer Logo" />
  <h1>Antigravity Tab Composer</h1>
  <p>
    <a href="https://github.com/Gurara-nya/antigravity-tab-composer/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/version-v1.5.0-6e93ff.svg" alt="Version v1.5.0" />
    <img src="https://img.shields.io/badge/python-3.9%2B-3776ab.svg" alt="Python 3.9+" />
    <img src="https://img.shields.io/badge/Antigravity-MCP%20App-8b5cf6.svg" alt="Antigravity MCP App" />
  </p>
  <p><strong>Context-aware inline ghost-text autocomplete (<code>Tab</code> to accept) for Google Antigravity App</strong></p>
  <p>为 Google Antigravity 打造的现代侧边栏实时灰字续写与 <code>Tab</code> 一键补全插件（基于官方 MCP Apps + Lifecycle Hooks）</p>
</div>

---

## 📸 界面预览 / Screenshots

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/composer-dark.png" alt="Dark Mode Inline Ghost Text" width="380" /><br />
      <sub><strong>深色模式 · 实时行内灰字续写与 Tab 补全</strong></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/composer-stats.png" alt="Light Mode & Local Usage Stats" width="380" /><br />
      <sub><strong>浅色模式 · 本地使用统计浮窗（离线隐私）</strong></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/settings-models.png" alt="Multi-Backend & Official Model Picker" width="380" /><br />
      <sub><strong>四大后端 · 标准模型预设 & 官方接口实时拉取</strong></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/settings-params.png" alt="Modern Parameter Studio" width="380" /><br />
      <sub><strong>参数工作室 · 一键场景预设与精细推理参数调节</strong></sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/screenshots/settings-shortcuts.png" alt="Shortcuts & Always-On-Top Floating Companion" width="380" /><br />
      <sub><strong>快捷键录制 & 置顶悬浮窗设置（支持全局热键 <code>Ctrl+Alt+T</code> 随时呼出）</strong></sub>
    </td>
  </tr>
</table>

---

## ✨ 特性 / Features

- **行内灰字实时续写 & 完整句锚定防抢答（Sentence-Anchored FIM）**：
  - 结合**当前对话最近几轮上下文 + 工作区文件名 + 已输入草稿**，强制模型以用户当前草稿一字不差开头生成完整句，后端精确切片出后半截，彻底杜绝普通对话模型“答非所问/抢答/重复开头”的问题。
- **现代毛玻璃界面与丝滑微动效**：
  - 全套极简统一线性 SVG 图标 + 精细悬停微动效（旋转、弹跳、位移）+ 顶栏一键跳转 GitHub 仓库。
  - **全链路补全动画**：预测时顶部极光流光细线 → 到达时 60fps 流式打字机渐显 + 微光扫过 + 弹性 `Tab` 提示标 → 按下 `Tab` / `Ctrl+→` 时新键入文本背后渲染像素对齐的极光高光锁定波纹 + `+N 字` 飘字反馈（支持在设置内关闭，并自动尊重系统 `prefers-reduced-motion`）。
  - 顶部三段式滑动胶囊一键切换 **自然续写 / 极短词组 / Prompt 扩写**。
- **本地离线使用统计（Local Analytics）**：
  - 实时统计累计节省输入字数、采纳次数与采纳率、平均推理延迟、缓存命中率及各后端调用分布，所有统计仅保存在本机 `${PLUGIN_DATA}/stats.json`，绝不上传。
- **置顶悬浮窗模式 + 全局启动快捷键（Floating Companion）**：
  - 点击顶栏的悬浮窗图标（或运行 `python install.py --float` / 双击 `launch_float.pyw`）即可拉起独立置顶悬浮窗，与侧边栏版共享同一套配置、API Key、上下文和统计。
  - 支持系统全局热键（默认 **`Ctrl + Alt + T`**，可在设置中自由录制）在任何窗口随时呼出/隐藏；写完按 `Enter` 自动收起悬浮窗、焦点回到 Antigravity 原生输入框并精准粘贴（可选粘贴后立即回车发送），按 `Esc` 瞬间收起。
  - 支持自定义悬浮窗**始终置顶**、**透明度（70%–100%）** 与 **全套可视化快捷键录制**。
- **完整可视化的推理与交互参数面板**：
  - 内置 **极速轻量 / 日常均衡 / 深度指令** 三套一键场景配置，支持精细调节 `Temperature`、`Top-P`、`Max Tokens`、`Reasoning Effort`（思考深度）、请求超时、停顿防抖延迟、最少触发字数、上下文轮数（支持设为 `0` 关闭）、自定义补全偏好提示词及一键恢复默认参数。
- **四大后端 + 官方模型标准名一键拉取**：
  - **OpenAI (GPT)**：原生支持 `gpt-5.4-mini`、`gpt-5.4-nano`、`gpt-5-nano`、`gpt-5-mini`、`gpt-4.1-mini`、`gpt-4o-mini` 等（自动适配 `reasoning_effort="none"|"minimal"` 与 `max_completion_tokens`）
  - **Google Gemini API**：支持 `gemini-2.5-flash-lite`、`gemini-2.5-flash` 等（支持 AI Studio 免费层，自动关闭 thinking 降延迟）
  - **任意 OpenAI 兼容 API**：内置 DeepSeek / 硅基流动 SiliconFlow / 阿里云百炼 Qwen / OpenRouter / Groq 一键预设，支持自定义中转站
  - **本地 Ollama**：支持 `qwen2.5:1.5b` / `qwen3:1.7b` 等纯离线小模型
  - **实时获取官方模型列表**：点击 `获取列表` 直接请求官方 `/models`（Gemini `/v1beta/models`、Ollama `/api/tags`）接口拉取可用标准模型 ID，自动过滤非文本模型并支持搜索选用，附官方模型文档直达链接。
- **中文输入法（IME）友好 & 零依赖跨平台**：
  - 拼音/五笔组合态期间自动静默，支持零闪烁前缀匹配裁剪；纯官方 Antigravity 插件机制，不修改软件本体；支持 Windows / macOS / Linux，Python 3.9+ 标准库即可运行（安装 `httpx` 时自动启用 HTTP 连接池加速）。
- **隐私与安全**：
  - API Key 仅保存在本机 `${PLUGIN_DATA}/config.json`，读取历史上下文时自动脱敏 `sk-` / `AIza` 等密钥模式，内部预测与统计工具对主 Agent 隐藏（`visibility: ["app"]`），不占用主对话上下文 token。

---

## 🏗 工作原理 / Architecture

```mermaid
flowchart LR
  H["Lifecycle Hooks<br/>(SessionStart / Pre / Post / Stop)"] -->|记录活跃会话与工作区| D[("${PLUGIN_DATA}")]
  T["Antigravity transcript.jsonl"] --> S["Local MCP Server<br/>(mcp/server.py + predictor.py)"]
  D --> S
  UI["Side Pane MCP App<br/>(Ghost Text + Animations + Stats + Param Studio)"] <-->|app.callServerTool| S
  S <-->|Low-latency API & /models| LLM["OpenAI GPT / Gemini / OpenAI-Compat / Ollama"]
  UI -->|app.sendMessage| Chat["当前 Antigravity 对话"]
```

---

## 🚀 快速安装 / Quick Install

### 环境要求
- Google Antigravity App（支持 MCP Apps，v2.34.0+）
- Python 3.9+（可选安装 `pip install httpx` 获得 HTTP 长连接提速）

### 方式一：一键脚本安装（推荐，自动适配当前 Python 路径）

```bash
git clone https://github.com/Gurara-nya/antigravity-tab-composer.git
cd antigravity-tab-composer
python install.py
```

macOS / Linux 如使用 `python3`：

```bash
python3 install.py
```

卸载插件（保留 `plugin_data` 里的个人配置与统计）：

```bash
python install.py --uninstall
```

### 方式二：直接克隆到 Antigravity 插件目录

```bash
git clone https://github.com/Gurara-nya/antigravity-tab-composer.git ~/.gemini/config/plugins/tab-composer
```

*(Windows PowerShell 路径为 `$HOME\.gemini\config\plugins\tab-composer`)*

---

## 📖 使用指南 / Usage

1. **打开侧边栏面板**（插件自动发现，无需重启 Antigravity）：
   - 在任意对话右侧辅助面板点击 **`+`** 菜单（或 **Overview > Plugins** / **`⋯` > Plugins**），选择 **Tab Composer**；
   - 或直接对 Antigravity 说「**打开 Tab Composer**」。
2. **配置模型与参数**：
   - 点击右上角设置图标，在 **OpenAI (GPT)** / **Gemini** / **兼容 API** / **Ollama** 之间切换并填入 API Key；
   - 点击下方常用模型标签，或点击 **`获取列表`** 实时拉取官方可用标准模型名；
   - 切到 **`推理与参数`** 标签页可一键切换场景预设或微调 Temperature / Max Tokens / 防抖延迟 / 思考深度；
   - 点击 **`测试连接`** 验证延迟和续写样例，然后 **`保存设置`**。
3. **开始输入**：停顿约 `260ms` 即可看到光标后流式灰字续写，`Tab` 一键接受，`Enter` 直接发送到当前对话。

---

## ⌨️ 快捷键 / Shortcuts

> 所有面板内快捷键与悬浮窗全局热键均可在 **设置 → 快捷键与悬浮** 中点击录制自由修改。

| 快捷键（默认） | 适用范围 | 功能 |
| :--- | :--- | :--- |
| `Ctrl + Shift + B` (`Cmd + Shift + B`) | Antigravity 原生 | 显示 / 隐藏右侧辅助面板 |
| `Ctrl + Shift + M` (`Cmd + Shift + M`) | Antigravity 原生 | 最大化 / 还原右侧辅助面板 |
| `Ctrl + Alt + T` | 悬浮窗全局热键 | 任意窗口随时呼出 / 隐藏置顶悬浮窗 |
| `Tab` | 面板 / 悬浮窗 | 接受全部灰字预测（或在 `@` 菜单中选中文件） |
| `Ctrl + →` / `Alt + →` | 面板 / 悬浮窗 | 逐词 / 逐短语接受部分预测 |
| `Alt + Space` / `Ctrl + .` | 面板 / 悬浮窗 | 立即强制重新预测 |
| `Alt + M` | 面板 / 悬浮窗 | 循环切换补全模式（自然 / 极短 / Prompt 扩写） |
| `Alt + S` | 面板 / 悬浮窗 | 打开 / 关闭本地统计浮窗 |
| `Ctrl + ,` | 面板 / 悬浮窗 | 打开 / 关闭设置中心 |
| `Esc` | 面板 / 悬浮窗 | 忽略预测 / 关闭浮窗（悬浮窗无弹窗时瞬间隐藏） |
| `@` | 面板 / 悬浮窗 | 模糊搜索并插入工作区文件路径 |
| `Enter` / `Shift + Enter` | 面板 / 悬浮窗 | 发送（或自动贴入原输入框） / 换行 |

---

## ⚡ 推荐低延迟模型 / Recommended Fast Models

| 后端 | 推荐标准模型 ID | 特点 |
| :--- | :--- | :--- |
| OpenAI (GPT) | `gpt-5.4-mini` / `gpt-5.4-nano` / `gpt-5-nano` | 支持 `reasoning_effort="none"`，延迟极低，口语续写最自然 |
| Google Gemini API | `gemini-2.5-flash-lite` / `gemini-2.5-flash` | 自动关闭 thinkingBudget，响应极快，AI Studio 提供免费额度 |
| DeepSeek | `deepseek-chat` | 中文语义连贯度极佳，国内直连稳定 |
| 硅基流动 SiliconFlow | `Qwen/Qwen2.5-7B-Instruct` / `Qwen/Qwen3-8B` | 速度快、价格极低、中文技术词准确 |
| 阿里云百炼 | `qwen-turbo-latest` / `qwen-flash` | 国内低延迟首选之一 |
| 本地 Ollama | `qwen2.5:1.5b` / `qwen3:1.7b` | 零费用、纯离线隐私 |

---

## 🧪 开发与测试 / Development

```bash
# 运行端到端冒烟测试（Hooks + MCP stdio + GPT/Gemini/Ollama 模型拉取 + 参数与统计 + HTML 组装）
python tests/test_smoke.py

# 如需更新内联的官方 @modelcontextprotocol/ext-apps SDK
python scripts/update_vendor_sdk.py
```

---

## 📄 开源协议 / License

本项目基于 [MIT License](LICENSE) 开源。内置的 `@modelcontextprotocol/ext-apps` 归属及许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
