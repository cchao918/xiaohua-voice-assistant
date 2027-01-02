# 小花语音助手 (Xiaohua Voice Assistant)

一个住进系统托盘的桌面语音助手：喊一声「小花宝宝」就能和本机 Qoder 对话，回答会自动朗读出来。默认使用 Qoder CLI（`qoderclicn`），也能在设置页切换为注入 Qoder CN 桌面端窗口。界面和提示全中文，托盘图标是一只三花猫喵～支持 Windows 与 deepin (Linux X11)。

## 功能

- **托盘菜单与激活/暂停**：左键点击托盘里的小猫头像可切换唤醒词监听的激活/暂停，点击时会弹出气泡提示当前状态；右键菜单提供「激活/暂停」「设置」「退出」三项，其中「激活/暂停」控制关键字「小花宝宝」的监听开关，暂停后立即停止收音。
- **语音唤醒**：激活状态下离线唤醒词持续监听（sherpa-onnx KWS），默认「小花宝宝」，可在设置页「唤醒词」或配置 `wake_word` 改成其他中文词（用 pypinyin 自动生成 KWS 关键词文件，保存后实时重载）。
- **离线识别**：Silero VAD 断句 + SenseVoice 中文语音识别，全部在本机完成。
- **Qoder CLI 后端（默认）**：调用本机 `qoderclicn`（Qoder CLI CN）的 print 模式非交互对话，不依赖 Qoder 桌面窗口；可配置 CLI 路径、工作目录、模型、权限模式、最大轮数、允许/禁止工具与额外参数，同一会话内自动 `--resume` 续接上下文。
- **切换 Qoder 桌面端注入**：在设置页「Qoder 交互方式」里可以切换为「注入新任务」（每次唤醒新建 Qoder 桌面任务）或「注入当前任务」（直接注入当前打开的任务），自动把说的话填进 Qoder CN 输入框并发送；同一轮连续对话都留在同一个任务里。
- **智能朗读**：
  - 日常问答 / 闲聊 → 朗读整段回复；
  - 办事类任务（会自动调用工具干活）→ 只播报关键信息、需要确认的问题和最终结果，中间过程不念；
  - 默认使用微软 Edge 神经网络语音（晓伊），失败时自动回退到系统离线语音（Windows SAPI / Linux espeak-ng）。
- **连续对话与朗读打断**：一次唤醒后可以连续说多句；没听清自动重试；说「拜拜 / 晚安」或静默超时回到唤醒词监听，说「退出小花」关闭程序。朗读回复时默认开启「唤醒词打断」：说到一半说唤醒词「小花」会立即停止朗读并直接重新聆听，方便马上说新命令调整（设置页可关闭）。
- **托盘与设置页**：右键托盘打开全中文设置页，可切换 CLI / 注入新任务 / 注入当前任务、调 CLI 参数、音色、语速、音调、唤醒词、唤醒应答语、等待时长、重试次数，支持开机自启。
- **对话日志**：CLI 命令行与桌面端界面两种后端的对话（用户说的话、完整回复、实际朗读文本、会话号/错误）都会按天滚动写入 `~/.local/share/xiaohua-voice-assistant/conversations/conversation-YYYY-MM-DD.log`（可读文本），同时完整内容也会追加到主日志 `xiaohua.log`（设置页「打开日志」可见）；默认保留最近 35 天（`conversation_log_keep_days` 可调，保证至少一个月）。
- **本地模型整理**：需要模型时可以把办事类回复交给本地 OpenAI 兼容网关精简成口语播报（可选，未配置 key 时自动用本地规则）。

## 目录结构

| 文件 | 说明 |
| --- | --- |
| `xiaohua_tray.py` | 程序入口：托盘图标、设置页（默认 CLI，可切换桌面端注入）、开机自启、后台启动语音助手 |
| `xiaohua_cli.py` | 命令行版入口（无界面）：复用语音主流程，支持 `--text` / `--speak` / `--once` / `--config` |
| `audio_in.py` | 麦克风输入抽象：优先 sounddevice(PortAudio)，缺失时回退 ALSA `arecord` |
| `xiaohua.py` | 语音主流程：唤醒、连续对话、Qoder CLI / 桌面端注入、跟踪回复并朗读 |
| `voice_io.py` | 唤醒词 (KWS)、VAD、识别 (ASR)、朗读 (TTS) 与可选的 LLM 精简 |
| `qoder_ui.py` | Qoder 桌面端注入入口（按平台自动选择实现）与会话解析导出 |
| `qoder_ui_win.py` | Windows：Qoder CN 窗口 UIA 自动化注入 |
| `qoder_ui_linux.py` | Linux X11：Qoder CN 窗口激活、`xdotool` + `xclip` 注入与新建任务 |
| `qoder_session.py` | 会话 jsonl 解析、回复提取、回复精简与朗读清洗（跨平台） |
| `qoder_cli.py` | Qoder CLI 后端：查找 `qoderclicn`、拼装参数、运行 print 模式并解析 `stream-json` 输出 |
| `app_env.py` | 配置读写与源码 / 打包运行时的路径统一 |
| `keywords.txt` | 唤醒词定义（「小花宝宝」） |
| `assets/xiaohua.ico` / `assets/xiaohua.png` | Windows / Linux 三花猫程序图标 |
| `start_xiaohua.sh` | Linux 源码启动脚本（使用项目内 `.venv`，支持 `--settings`、`--backend desktop_new` / `desktop_current`） |
| `start_xiaohua_cli.sh` | 命令行版启动脚本（优先 `.venv`，其次系统 `python3`，参数原样传给 `xiaohua_cli.py`） |
| `build_deepin.sh` | deepin/Linux 一键构建：依赖、模型、PyInstaller 打包与 `.deb` |
| `config.example.json` | 配置示例（不含敏感信息） |

## 直接使用打包好的安装包（推荐）

到本仓库的 Releases 下载 `XiaohuaVoiceAssistant-v1.0.0-win64.zip`，解压到任意目录（例如 `D:\soft\XiaohuaVoiceAssistant`），双击其中的 `XiaohuaVoiceAssistant.exe` 即可。

- 安装包已自带全部依赖和离线语音模型（约 440MB），无需安装 Python。
- 首次运行会在同目录生成 `config.json` 和 `xiaohua.log`，并默认写入开机自启。
- 需要本机已安装并登录 **Qoder CN** 桌面端（默认窗口标题 `Qoder CN`）。

## 从源码运行

要求 Windows 10/11、Python 3.10+（开发使用 3.15）。

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install sherpa-onnx  ; 或其他方式安装 sherpa-onnx
```

语音模型需要放到 `models/` 目录（或在 `config.json` 中将 `models_dir` 指向模型目录）：

```
models/
├── kws/                  # sherpa-onnx zipformer 中文唤醒词模型 (wenetspeech)
│   ├── tokens.txt
│   ├── encoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx
│   ├── decoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx
│   └── joiner-epoch-99-avg-1-chunk-16-left-64.int8.onnx
├── sense-voice/          # SenseVoice 小模型 int8
│   ├── model.int8.onnx
│   └── tokens.txt
└── silero_vad.onnx
```

模型可从 [sherpa-onnx Releases](https://github.com/k2-fsa/sherpa-onnx/releases) 下载（`kws` 为 `sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01`，ASR 为 `sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17`，VAD 为 `silero_vad.onnx`）。

然后运行：

```bat
start_xiaohua.bat
```

首次运行可复制 `config.example.json` 为 `config.json` 按需修改。

## 打包成免安装程序

```bat
.venv\Scripts\pyinstaller.exe --noconfirm --clean --windowed --onedir ^
  --name XiaohuaVoiceAssistant --icon assets\xiaohua.ico ^
  --collect-all sherpa_onnx --collect-all sounddevice --collect-all edge_tts ^
  --collect-all miniaudio --collect-all comtypes ^
  --add-data "models;models" --add-data "keywords.txt;." --add-data "assets\xiaohua.ico;." ^
  xiaohua_tray.py
```

产物在 `dist/XiaohuaVoiceAssistant/`，把整个目录复制走即可运行。

## deepin / Linux 版本

支持 deepin 25/27 等 X11 桌面环境（Qoder CN 桌面端运行在 X11 下；纯 Wayland 环境未适配）。

### 一键构建

```bash
./build_deepin.sh
```

脚本会依次完成：检查并安装系统依赖（`libportaudio2`、`xdotool`、`xclip`、`wmctrl`、`espeak-ng` 等）→ 创建 `.venv` 安装 Python 依赖（默认使用阿里云 PyPI 镜像，可用 `PIP_MIRROR=...` 覆盖）→ 下载离线语音模型到 `models/` → 生成图标 → PyInstaller 打包 → 生成 `.deb`。产物：

- 免安装目录：`dist/XiaohuaVoiceAssistant/`
- 安装包：`release/xiaohua-voice-assistant_<版本>_amd64.deb`（可用 `VERSION=1.0.1 ./build_deepin.sh` 指定版本）

### 安装与运行

```bash
# 方式一：安装 .deb（依赖缺失时用 sudo apt -f install -y 补齐）
sudo dpkg -i release/xiaohua-voice-assistant_1.0.0_amd64.deb
# 启动（或从启动器搜索「小花语音助手」）
xiaohua-voice-assistant

# 方式二：从源码直接运行（先执行过一次 build_deepin.sh）
./start_xiaohua.sh              # 默认 Qoder CLI 后端
./start_xiaohua.sh --settings   # 启动并打开设置页
./start_xiaohua.sh --backend desktop_new  # 本次改为注入新任务（desktop_current=注入当前任务）
```

Linux 下配置与日志位置：

- 配置：`~/.config/xiaohua-voice-assistant/config.json`
- 日志：`~/.local/share/xiaohua-voice-assistant/xiaohua.log`
- 开机自启：`~/.config/autostart/xiaohua-voice-assistant.desktop`

### Linux 实现说明

- **注入 Qoder CN**：通过 X11 激活 `Qoder CN` 窗口；新开任务优先调用 `~/.local/bin/qoder-new-task.sh`（即 Deepin 全局快捷键 `Super+Space`「新建 agent 窗口」绑定的脚本），不存在时回退发送 `Super+Space`；随后用 `xdotool` 聚焦输入框、`xclip` 写剪贴板后 `Ctrl+V` 粘贴、`Return` 发送；发送前会尝试读取输入框草稿，有草稿时不覆盖。
- **回复跟踪**：解析 `~/.qoder-cn/projects/*/*.jsonl`（同时兼容桌面端普通 user 条目和 CLI 桥接的 `queued_command` 条目）。
- **朗读与播放**：`edge-tts` 合成后用 `paplay`（依次回退 `pw-play`、`aplay`、`sounddevice`）播放；离线回退使用 `espeak-ng`（中文 `cmn` 语音）。
- **托盘与自启**：PySide6 `QSystemTrayIcon`（DDE 托盘），开机自启写入 XDG autostart，单实例用 `flock` 文件锁。

## Qoder CLI（默认后端）与切换桌面端注入

小花默认调用本机的 Qoder CLI CN，不需要打开 Qoder 窗口：

```bash
# 安装 Qoder CLI CN（Linux/macOS）
curl -fsSL https://static.qoder.com.cn/qoder-cli-cn/install.sh | bash
# 首次登录（浏览器授权）
qoderclicn login
```

在设置页的「Qoder 交互方式」分组里：

- **交互方式**默认是「Qoder CLI（命令行交互，默认）」，点「检测 CLI」可确认 `qoderclicn` 可用后保存；
- 也可以切换为「注入新任务（每次唤醒新建 Qoder 任务）」，此时每次唤醒会新建一个 Qoder 桌面任务并把话填进去；
- 也可以切换为「注入当前任务（直接注入当前打开的任务）」，不会新建任务，直接填进当前打开的 Qoder 窗口；
- 临时切换也可以用启动参数：`./start_xiaohua.sh --backend desktop_new`、`./start_xiaohua.sh --backend desktop_current` 或 `./start_xiaohua.sh --cli`（对应配置 `backend` 字段；旧值 `desktop` 会按 `new_task_per_wake` 自动映射）。

CLI 后端以 `qoderclicn --output-format stream-json -p "指令"` 非交互运行，逐行解析事件判断是否调用了工具（决定精简朗读还是整段朗读），并从结果事件取最终回复；连续对话会带上上一次的 `--resume <session_id>` 续接上下文，CLI 模式下每次唤醒默认新开会话（由 `new_task_per_wake` 控制）。工作目录默认是用户主目录，可在设置里改；需要无人值守干活时把「权限模式」设为「跳过所有权限检查」（默认）。

## 命令行版（无界面）

不想开桌面/托盘、或者要跑在无图形环境的 Linux 上时，用命令行入口 `xiaohua_cli.py`（不 import PySide6，配置和语音流程与桌面版共用）：

```bash
./start_xiaohua_cli.sh                       # 常驻监听唤醒词「小花宝宝」，日志输出到终端和 xiaohua.log
./start_xiaohua_cli.sh --once                # 完成一次唤醒对话后退出
./start_xiaohua_cli.sh --text "今天天气怎么样"  # 文字模式：发给 CLI 后端并打印回复（不收音）
./start_xiaohua_cli.sh --text "你好" --speak   # 文字模式并朗读回复
./start_xiaohua_cli.sh --config /path/config.json
```

- **录音**：`audio_backend` 默认 `auto`——优先用 `sounddevice`（PortAudio），没有时自动回退 `arecord -f S16_LE -r 16000 -c 1 -t raw`。精简系统装 `alsa-utils` 即可（OpenWrt/iStoreOS：`opkg install alsa-utils kmod-usb-audio`）。
- **播音**：与桌面版共用 `paplay` → `pw-play` → `aplay` → `sounddevice` 的 fallback 链。
- **无桌面注入**：命令行版只用 `backend=cli`（`qoderclicn`）；`Ctrl+C` / `SIGTERM` 会打印日志并停止收音退出。
- **musl 系统提示**：iStoreOS/OpenWrt 是 musl 且装不了 PyPI 的 glibc wheel，`sherpa-onnx` 等要在 glibc 的 Docker 容器里跑并透传 `/dev/snd`；脚本本身（`--text` 文字模式）只需 Python 3。

## 配置说明（config.json）

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `models_dir` | `models` | 模型目录（打包版相对于内置资源目录） |
| `keywords_file` | `keywords.txt` | 默认唤醒词文件（自定义 `wake_word` 时会自动生成对应关键词文件） |
| `wake_word` | `小花宝宝` | 唤醒词，支持任意中文词（需 KWS tokens 能拼出拼音） |
| `input_device` | `null` | 输入设备（sounddevice 的设备索引或 arecord 的 `-D` 设备名，如 `plughw:1,0`） |
| `audio_backend` | `auto` | 录音后端：`auto`（优先 sounddevice，缺失回退 arecord）/ `sounddevice` / `arecord` |
| `tts_engine` | `edge` | `edge` 神经网络语音 / `sapi` 系统离线语音 |
| `tts_voice` | `zh-CN-XiaoyiNeural` | Edge 音色 |
| `tts_rate` / `tts_pitch` | `+8%` / `+15Hz` | 朗读语速 / 音调 |
| `max_speak_chars` | `1500` | 日常回复最长朗读字数 |
| `max_task_speak_chars` | `300` | 办事类回复精简朗读字数上限 |
| `wake_reply` | `来啦来啦～人家来啦呀～` | 唤醒应答语 |
| `wake_reply_rate` / `wake_reply_pitch` | `-25%` / `+38Hz` | 唤醒应答语语速 / 音调 |
| `autostart` | `true` | 开机自启（写入 HKCU Run） |
| `new_task_per_wake` | `true` | 仅 CLI 模式：每次唤醒新开一个 Qoder CLI 会话（连续对话留在同一个会话里） |
| `wake_interrupt` | `true` | 朗读回复时支持唤醒词打断：说唤醒词立即停止朗读并重新聆听（默认开启） |
| `conv_timeout_sec` | `8` | 连续对话每轮等待说话秒数 |
| `max_capture_retries` | `2` | 没听清时的自动重试次数 |
| `qoder_window_title` | `Qoder CN` | Qoder 窗口标题 |
| `projects_dir` | 空（自动用 `~/.qoder-cn/projects`） | Qoder 会话记录目录 |
| `backend` | `cli` | 交互方式：`cli`（默认，Qoder CLI）/ `desktop_new`（注入新任务）/ `desktop_current`（注入当前任务）；旧值 `desktop` 自动映射 |
| `cli_command` | 空（自动检测 `qoderclicn` / `qodercn` / `qoder`） | Qoder CLI 可执行文件路径 |
| `cli_cwd` | 空（用户主目录） | CLI 工作目录（`-w`） |
| `cli_model` | 空（CLI 默认模型） | 指定模型（`--model`） |
| `cli_permission_mode` | `bypass` | `bypass`（跳过所有权限检查，默认）/ `default` / `accept_edits` |
| `cli_max_turns` | `0` | 最大对话轮数（0 为不限） |
| `cli_allowed_tools` / `cli_disallowed_tools` | 空 | 允许 / 禁止的工具，逗号分隔，如 `Read,Write` |
| `cli_extra_args` | 空 | 附加给 CLI 的额外参数 |
| `llm_url` / `llm_model` | 本地网关 / `DeepSeek-V4.1-Flash` | 可选：办事回复精简用的 OpenAI 兼容接口 |
| `llm_api_key` | 空 | 可选：上面接口的密钥；留空时不启用，改用本地规则精简 |

> 注意：`config.json` 里可能包含你的 `llm_api_key`，已在 `.gitignore` 中排除，请不要把它提交进仓库。

## 使用方式

1. 启动后程序缩在托盘里（三花猫头像），默认激活并监听唤醒词「小花宝宝」，同时播报「小花语音助手已启动」。
2. 喊「小花宝宝」→ 小花软萌地回你一句「来啦来啦～人家来啦呀～」并发出一声提示音，随后直接说指令；左键点托盘小猫头像或右键菜单「激活/暂停」可以切换唤醒词监听开关，点击时会弹出气泡提示（设置页里的「立即唤醒小花」仍可跳过唤醒词直接开始聆听）。
3. 默认小花会调用 Qoder CLI 处理指令，等回复后自动朗读；如果在设置页切换成「注入新任务」或「注入当前任务」，则会把指令填进 Qoder CN 窗口（前者每次唤醒新建任务，后者直接注入当前任务）。说完可以紧接着追问，会留在同一个会话里。
4. 想结束对话说「拜拜 / 再见 / 晚安」；想打开设置右键托盘图标；说「退出小花」或点设置页里的「退出小花」可以彻底关闭程序。

## 已知限制

- 桌面端注入和朗读依赖 Qoder CN 桌面端的窗口标题 `Qoder CN` 和界面控件名称，Qoder 大版本更新后可能需要调整。
- Windows 依赖 UIAutomation；Linux 依赖 X11（`xdotool` / `xclip` / `wmctrl`），Wayland 原生会话需要切到 X11 或 XWayland 后使用，且 Linux 下无法读取 Qoder 是否正在生成/输入框精确内容，草稿检测仅作尽力判断。
- Edge 神经网络语音需要联网；断网时会自动回退到系统离线语音（Windows SAPI / Linux espeak-ng，音色不如神经网络自然）。
- 默认使用 Qoder CLI 需要本机已安装并登录 `qoderclicn`；切换到桌面端注入时需要 Qoder CN 桌面端（默认窗口标题 `Qoder CN`）。

## 协议

MIT License
