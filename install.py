#!/usr/bin/env python3
"""
NOVA Install Script
config.yaml পড়ে শুধু দরকারি packages install করে
"""
import subprocess
import sys
import yaml

def run(cmd):
    print(f"  → {cmd}")
    result = subprocess.run(cmd, shell=True)
    return result.returncode == 0

def pip(packages):
    pkgs = " ".join(packages)
    return run(f"{sys.executable} -m pip install {pkgs} --break-system-packages -q")

# Config load
config = yaml.safe_load(open("config.yaml"))
features = config["features"]
hardware = config.get("hardware", {})
gpu_available = bool(hardware.get("gpu_available", False))
gpu_features = config.get("gpu_features", {})

def feature_enabled(name):
    if not features.get(name):
        return False
    if gpu_features.get(name) and not gpu_available:
        return False
    return True

print("=" * 50)
print("NOVA Agent - Installing dependencies")
print("=" * 50)

# Always required
print("\n[1/8] Core packages...")
pip(["python-dotenv", "pyyaml", "httpx", "aiofiles",
     "pyautogui", "mss", "pillow", "psutil", "loguru"])

# Voice input - Whisper
if feature_enabled("voice_input"):
    print("\n[2/8] Voice Input (Whisper)...")
    pip(["openai-whisper", "sounddevice", "numpy"])
    run("sudo apt-get install -y ffmpeg portaudio19-dev -q 2>/dev/null || true")
else:
    print("\n[2/8] Voice Input - SKIPPED (config off)")

# Voice output - edge-tts
if feature_enabled("voice_output"):
    print("\n[3/8] Voice Output (edge-tts)...")
    pip(["edge-tts"])
else:
    print("\n[3/8] Voice Output - SKIPPED (config off)")

# Browser tool
if feature_enabled("browser_tool"):
    print("\n[4/8] Browser Tool (Playwright)...")
    pip(["playwright"])
    run(f"{sys.executable} -m playwright install chromium")
    run(f"{sys.executable} -m playwright install-deps chromium 2>/dev/null || true")
    if feature_enabled("smart_browser"):
        print("  → Smart browser dependencies")
        pip(["openai", "google-genai", "pydantic", "screeninfo", "markdownify", "requests"])
else:
    print("\n[4/8] Browser Tool - SKIPPED (config off)")

# Vision
if feature_enabled("vision"):
    print("\n[5/8] Vision (API-based, no install needed)...")
    print("  → Qwen-VL via OpenRouter API")
else:
    print("\n[5/8] Vision - SKIPPED (config off)")

# Memory
if feature_enabled("long_term_memory"):
    print("\n[6/8] Long-term Memory (ChromaDB)...")
    pip(["chromadb"])
else:
    print("\n[6/8] Long-term Memory - SKIPPED (config off)")

# Cost tracker - always on if enabled
if feature_enabled("cost_tracker"):
    print("\n[7/8] Cost Tracker...")
    pip(["rich"])  # pretty terminal output
else:
    print("\n[7/8] Cost Tracker - SKIPPED (config off)")

# UI Overlay
if feature_enabled("screen_overlay"):
    print("\n[8/8] Screen Overlay (PyQt6)...")
    pip(["PyQt6"])
else:
    print("\n[8/8] Screen Overlay - SKIPPED (config off)")

print("\n[GPU Features]")
for feature_name, needs_gpu in gpu_features.items():
    if needs_gpu and not gpu_available:
        print(f"  → {feature_name}: SKIPPED (GPU unavailable)")

print("\n" + "=" * 50)
print("✅ Installation complete!")
print("\nNext steps:")
print("  1. cp .env.example .env")
print("  2. nano .env  (API key দাও)")
print("  3. python main.py")
print("=" * 50)
