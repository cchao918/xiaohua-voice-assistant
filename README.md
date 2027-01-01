# 小花语音助手 (Xiaohua Voice Assistant)

一个住进 Windows 系统托盘的桌面语音助手：喊一声「小花小花」就能和本机的 Qoder CN 对话，回答会自动朗读出来。界面和提示全中文，托盘图标是一只三花猫喵～

## 功能

- **语音唤醒**：离线唤醒词「小花小花」（sherpa-onnx KWS），也可以左键点击托盘里的小猫头像直接唤醒。
- **离线识别**：Silero VAD 断句 + SenseVoice 中文语音识别，全部在本机完成。
- **注入 Qoder 桌面端**：自动把说的话填进 Qoder CN 输入框并发送；每次唤醒新开一个任务，连续对话留在同一个任务里。
- **智能朗读**：
  - 日常问答 / 闲聊 → 朗读整段回复；
  - 办事类任务（会自动调用工具干活）→ 只播报关键信息、需要确认的问题和最终结果，中间过程不念；
  - 默认使用微软 Edge 神经网络语音（晓伊），失败时自动回退到系统离线 SAPI 语音。
- **连续对话**：一次唤醒可以说多句；没听清自动重试；说「拜拜 / 晚安」结束，说「退出小花」关闭程序。
- **托盘与设置页**：右键托盘打开全中文设置页，可调音色、语速、音调、唤醒应答语、等待时长、重试次数，支持开机自启。
- **本地模型整理**：需要模型时可以把办事类回复交给本地 OpenAI 兼容网关精简成口语播报（可选，未配置 key 时自动用本地规则）。

## 目录结构

| 文件 | 说明 |
| --- | --- |
| `xiaohua_tray.py` | 程序入口：托盘图标、设置页、开机自启、后台启动语音助手 |
| `xiaohua.py` | 语音主流程：唤醒、连续对话、注入 Qoder、跟踪回复并朗读 |
| `voice_io.py` | 唤醒词 (KWS)、VAD、识别 (ASR)、朗读 (TTS) 与可选的 LLM 精简 |
| `qoder_ui.py` | Qoder CN 窗口 UI 自动化注入、会话 jsonl 解析、回复精简与朗读清洗 |
| `app_env.py` | 配置读写与源码 / 打包运行时的路径统一 |
| `keywords.txt` | 唤醒词定义 |
| `assets/xiaohua.ico` | 三花猫程序图标 |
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

## 配置说明（config.json）

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `models_dir` | `models` | 模型目录（打包版相对于内置资源目录） |
| `keywords_file` | `keywords.txt` | 唤醒词文件 |
| `tts_engine` | `edge` | `edge` 神经网络语音 / `sapi` 系统离线语音 |
| `tts_voice` | `zh-CN-XiaoyiNeural` | Edge 音色 |
| `tts_rate` / `tts_pitch` | `+8%` / `+15Hz` | 朗读语速 / 音调 |
| `max_speak_chars` | `1500` | 日常回复最长朗读字数 |
| `max_task_speak_chars` | `300` | 办事类回复精简朗读字数上限 |
| `wake_reply` | `来啦来啦～人家来啦呀～` | 唤醒应答语 |
| `wake_reply_rate` / `wake_reply_pitch` | `-25%` / `+38Hz` | 唤醒应答语语速 / 音调 |
| `autostart` | `true` | 开机自启（写入 HKCU Run） |
| `new_task_per_wake` | `true` | 每次唤醒新开 Qoder 任务 |
| `conv_timeout_sec` | `8` | 连续对话每轮等待说话秒数 |
| `max_capture_retries` | `2` | 没听清时的自动重试次数 |
| `qoder_window_title` | `Qoder CN` | Qoder 窗口标题 |
| `projects_dir` | 空（自动用 `~/.qoder-cn/projects`） | Qoder 会话记录目录 |
| `llm_url` / `llm_model` | 本地网关 / `DeepSeek-V4.1-Flash` | 可选：办事回复精简用的 OpenAI 兼容接口 |
| `llm_api_key` | 空 | 可选：上面接口的密钥；留空时不启用，改用本地规则精简 |

> 注意：`config.json` 里可能包含你的 `llm_api_key`，已在 `.gitignore` 中排除，请不要把它提交进仓库。

## 使用方式

1. 启动后程序缩在托盘里（三花猫头像），并播报「小花语音助手已启动」。
2. 喊「小花小花」或左键点托盘小猫头像 → 小花软萌地回你一句「来啦来啦～人家来啦呀～」并发出一声提示音，随后直接说指令。
3. 小花会把指令发进 Qoder CN 的新任务里，等 Qoder 回复后自动朗读；说完可以紧接着追问，会留在同一个任务里。
4. 想结束对话说「拜拜 / 再见 / 晚安」；想打开设置右键托盘图标；说「退出小花」或点设置页里的「退出小花」可以彻底关闭程序。

## 已知限制

- 注入和朗读依赖 Qoder CN 桌面端的窗口标题 `Qoder CN` 和界面控件名称，Qoder 大版本更新后可能需要调整。
- Edge 神经网络语音需要联网；断网时会自动回退到系统离线语音（音色不如神经网络自然）。
- 仅支持 Windows。

## 协议

MIT License
