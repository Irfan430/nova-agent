#!/usr/bin/env python3
"""
NOVA Autonomous OS Agent vNext
Usage:
  python main.py
  python main.py --text
  python main.py --desktop
  python main.py --text --goal "echo hello"
"""
import os
import platform
import signal
import sys

from dotenv import load_dotenv
from loguru import logger

from runtime.controller import NovaAppController


load_dotenv()

if not os.getenv("OPENROUTER_API_KEY"):
    print("OPENROUTER_API_KEY not set. Copy .env.example to .env and add the key.")
    sys.exit(1)

_PLATFORM = platform.system()
_PLATFORM_INFO = f"{_PLATFORM} {platform.version()[:30]} ({platform.machine()})"
logger.info(f"Platform: {_PLATFORM_INFO}")

_controller: NovaAppController | None = None


def _handle_shutdown(signum: int, frame) -> None:
    logger.info(f"Signal {signum} received - shutting down gracefully...")
    global _controller
    if _controller:
        _controller.shutdown()
    print("\nNOVA shutting down...")
    raise SystemExit(0)


signal.signal(signal.SIGINT, _handle_shutdown)
if _PLATFORM != "Windows":
    signal.signal(signal.SIGTERM, _handle_shutdown)


def text_mode(controller: NovaAppController, single_goal: str | None = None):
    snapshot = controller.snapshot()
    health = snapshot.get("health", {})
    print("NOVA Agent running in text mode")
    print(f"Health: {health}")
    print("Commands: exit, quit, stats, log")

    if single_goal:
        result = controller.submit_message(single_goal).result()
        print(result.get("summary", result))
        return

    while True:
        goal = input("Goal: ").strip()
        if not goal:
            continue
        if goal.lower() in {"exit", "quit", "বন্ধ"}:
            break
        if goal.lower() == "stats":
            tasks = controller.snapshot().get("tasks", [])
            print(f"Tasks: {len(tasks)}")
            continue
        if goal.lower() == "log":
            for event in controller.snapshot().get("tool_events", [])[-10:]:
                print(event)
            continue

        result = controller.submit_message(goal).result()
        print(result.get("summary", result))


def main():
    global _controller
    args = sys.argv[1:]
    force_text = "--text" in args
    force_desktop = "--desktop" in args
    single_goal = None
    if "--goal" in args:
        idx = args.index("--goal")
        if idx + 1 < len(args):
            single_goal = args[idx + 1]

    controller = NovaAppController(enable_voice_listener=not force_text)
    controller.start()
    _controller = controller

    if force_text:
        try:
            text_mode(controller, single_goal=single_goal)
        finally:
            controller.shutdown()
        return

    try:
        if force_desktop:
            from ui.overlay import NovaOverlay

            overlay = NovaOverlay(controller=controller)
            overlay.start(initial_goal=single_goal or "")
            return

        from ui.web import NovaWebServer

        web = NovaWebServer(controller=controller)
        web.start()
        urls = web.urls()
        print("\nNOVA Web UI is running")
        print(f"Desktop local: {urls['localhost']}")
        print(f"Desktop LAN:   {urls['lan']}")
        print(f"Mobile local:  {urls['mobile_localhost']}")
        print(f"Mobile LAN:    {urls['mobile_lan']}")
        print("Open the Mobile LAN link from your phone on the same Wi‑Fi network.")
        if single_goal:
            controller.submit_message(single_goal)
        web.wait_forever()
    finally:
        controller.shutdown()


if __name__ == "__main__":
    main()
