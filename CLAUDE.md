# NOVA — Autonomous OS Agent v9

## What NOVA Is

NOVA is a Claude Computer Use clone built with open-source models via OpenRouter.
It runs an OODA loop (Observe → Think → Act → Verify → Replan) autonomously on Kali Linux.
Voice is Bengali (Whisper STT + edge-tts TTS). One planner LLM drives 7 tools.

## Architecture

```
Single Reasoning Agent with Model Routing
         ↓
    OODA Loop (core/loop.py)
    + Self-Correction + Stuck Detection
    + Context Compression + Session Logging
         ↓
  ┌──────┬──────┬──────┬──────┬──────┬──────┬──────┐
  │compu │bash  │browse│file  │system│git   │reveng│
  │ter   │      │r     │      │      │      │      │
  └──────┴──────┴──────┴──────┴──────┴──────┴──────┘
```

## Models (via OpenRouter)

| Role      | Model                          | Config Key         |
|-----------|--------------------------------|--------------------|
| Planner   | google/gemini-2.5-flash        | models.planner     |
| Vision    | google/gemini-2.5-flash        | models.vision      |
| Verifier  | google/gemini-2.5-flash        | models.verifier    |
| Coder     | qwen/qwen2.5-coder-32b-instruct| models.coder       |

**Model Routing**: Reasoner auto-selects best model based on task type keywords (code→coder, vision→vision, etc.)

**Context Compression**: When history exceeds 20 turns, old context is summarized into a compressed form.

## Files

```
nova/
├── main.py                  Entry point. --text, --goal flags. Health check + text/voice mode.
├── config.yaml              Feature flags + model selection. Off = skip install.
├── install.py               Installs packages based on config.yaml flags.
├── .env.example             Required env vars template.
├── requirements.txt         All Python dependencies.
│
├── core/
│   ├── loop.py              NOVALoop — OODA engine with self-correction, stuck detection,
│   │                        session logging, context compression, stop support.
│   └── reasoner.py          Reasoner — OpenRouter API calls. decompose/decide/replan.
│                            Model routing, context compression, exponential backoff.
│
├── tools/
│   ├── base.py              BaseTool + ToolResult dataclass. All tools inherit BaseTool.
│   ├── computer.py          ComputerTool — PyAutoGUI + mss. Unicode type via xdotool.
│   ├── bash.py              BashTool — asyncio subprocess. Blocks DANGEROUS_PATTERNS.
│   ├── browser.py           BrowserTool — Playwright + CDP. Network logging, reverse_engineer_api,
│   │                        extract_text, scroll_page, go_forward, element screenshots.
│   ├── file.py              FileTool — aiofiles async file ops + search + zip.
│   ├── system.py            SystemTool — psutil + cross-platform. Clipboard, volume, notification,
│   │                        network info, battery, screenshot save, file download, terminal.
│   ├── git.py               GitTool — Git CLI + GitHub API.
│   ├── reveng.py            ReverseEngineerTool — binary analysis, strings, entropy, YARA.
│   └── smart_browser.py     SmartBrowserTool — browser-use Agent (opt-in).
│
├── vision/
│   └── screen.py            ScreenReader — sends base64 PNG to vision model via OpenRouter.
│
├── voice/
│   ├── stt.py               STT — Whisper tiny, Bengali, wake word detection.
│   └── tts.py               TTS — edge-tts Bengali, async queue playback via pygame.
│
├── memory/
│   └── memory.py            ShortTermMemory (last 20) + LongTermMemory (JSON patterns) +
│                            CheckpointManager + SessionJournal.
│
├── tracking/
│   └── cost.py              CostTracker — logs every API call with USD cost. RATES dict.
│
├── modules/
│   └── cost_display.py      CostDashboard — terminal + UI cost display with warnings.
│
├── utils/
│   ├── retry.py             @retry decorator — exponential backoff for any async function.
│   └── session_logger.py    SessionLogger — per-action JSONL logging.
│
├── ui/
│   └── overlay.py           NovaOverlay (PyQt6, daemon thread) + DummyOverlay fallback.
│                            Goal display, stop button, activity log, step progress, thinking.
│
└── prompts/
    ├── system/main.txt      System role definition with full tool list.
    ├── system/rules.txt     Safety rules.
    ├── phases/think.txt     Action decision prompt with all tools documented.
    ├── phases/verify.txt    Before/after comparison prompt.
    ├── phases/replan.txt    Error recovery prompt.
    ├── phases/decompose.txt Task breakdown prompt with pattern context.
    ├── phases/compress.txt  History compression prompt.
    └── tools/browser.txt    Browser tool usage guidelines.
```

## Key Design Decisions

### 1. ToolResult always returned
Every tool method must return a `ToolResult`. Never raise from tools — catch and return `ToolResult(success=False, error=str(e))`.

### 2. BaseTool.execute() dispatches by name
`tool.execute("click", x=100, y=200)` → calls `tool.click(x=100, y=200)`.

### 3. Bengali Unicode typing
`ComputerTool.type_text()` uses: xdotool → clipboard paste → pyautogui fallback.

### 4. Model routing
`Reasoner._route_model()` selects best model based on task keywords. Code tasks → coder model, vision → vision model, etc.

### 5. Context compression
When history > 20 turns, `Reasoner.compress_history()` summarizes old turns into a single message to save tokens.

### 6. Self-correction loop
After each tool execution, visual verification compares before/after screenshots. Stuck detection triggers after 2 identical screenshots.

### 7. JSON-based pattern memory
`LongTermMemory` uses simple JSON file + SequenceMatcher for similarity. No ChromaDB dependency required. Max 500 patterns (FIFO).

### 8. Session logging
`SessionLogger` writes every action to `logs/session_YYYYMMDD_HHMMSS.jsonl` with tool, function, params, success, duration, cost.

### 9. Graceful stop
`NOVALoop.request_stop()` sets a flag checked between steps. Overlay stop button calls this.

### 10. Config flags control imports
`config.yaml` features flags are checked before importing voice/browser/overlay modules.

## How to Run

```bash
# First time
python install.py
cp .env.example .env
# Edit .env: add OPENROUTER_API_KEY

# Run (text mode)
python main.py --text

# Run with single goal
python main.py --text --goal "স্ক্রিনশট নাও এবং কী দেখছ বলো"

# Run (voice mode)
python main.py
```

## How to Test

```bash
# Full test suite (85 tests)
python test_tools.py

# Individual checks
python -c "from core.loop import NOVALoop; print('OK')"
python -c "from modules.cost_display import CostDashboard; print('OK')"
python -c "from utils.retry import retry; print('OK')"
```

## Text Mode Commands

| Command | Description |
|---------|-------------|
| `stats` | Journal statistics |
| `log` | Recent 10 tasks |
| `cost` | Cost dashboard |
| `patterns` | Learned patterns |
| `exit` / `quit` / `বন্ধ` | Exit NOVA |

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| OPENROUTER_API_KEY | Yes | OpenRouter API key |
| GITHUB_TOKEN | No | GitHub API token |
| NOVA_LOG_LEVEL | No | INFO (default) |
| NOVA_DATA_DIR | No | ./data (default) |

## Cost Estimates (per task, rough)

| Task Complexity | Estimated Cost |
|----------------|----------------|
| Simple (1-3 steps) | $0.001–$0.005 |
| Medium (5-10 steps) | $0.005–$0.05 |
| Complex (>10 steps) | $0.05–$0.20 |

Session cost limit is set in `config.yaml limits.session_cost_limit_usd` (default $2.00).
