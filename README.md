# ⚡ NOVA — Autonomous OS Agent

## Quick Start

```bash
# 1. Dependencies install
python install.py

# 2. API key set করো
cp .env.example .env
nano .env   # OPENROUTER_API_KEY দাও

# 3. চালাও
python main.py
```

## Structure
```
nova/
├── core/loop.py        ← OODA engine (মূল brain)
├── tools/              ← 5 tools (computer, bash, browser, file, system)
├── vision/screen.py    ← Qwen-VL screenshot reader
├── voice/              ← Whisper STT + edge-tts TTS (Bengali)
├── memory/memory.py    ← Short + Long term memory
├── tracking/cost.py    ← Token + USD tracker
├── ui/overlay.py       ← Screen overlay
├── prompts/            ← System + Phase + Tool prompts (.txt)
├── config.yaml         ← Feature on/off
└── main.py             ← Entry point
```

## Config
`config.yaml`-এ feature on/off করো।
Off করলে সেই package install হবে না।

## Claude Code দিয়ে improve করতে
```bash
cd nova
claude
> browser_tool এর CDP interception আরো robust করো
```
