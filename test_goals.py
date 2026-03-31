#!/usr/bin/env python3
"""Test NOVA with specific goals"""
import asyncio
import os
import sys
from pathlib import Path

# Set working directory to nova project
os.chdir(Path(__file__).parent)

from dotenv import load_dotenv
load_dotenv()

async def run_goal(nova, goal, timeout_sec=180):
    print(f"\n{'='*60}")
    print(f"GOAL: {goal}")
    print('='*60)
    try:
        result = await asyncio.wait_for(nova.run(goal), timeout=timeout_sec)
        print(f"\n[DONE] Result: {result}")
        return result
    except asyncio.TimeoutError:
        print(f"\n[TIMEOUT] Goal timed out after {timeout_sec}s")
        return {"success": False, "error": "timeout"}
    except Exception as e:
        print(f"\n[ERROR] {e}")
        import traceback; traceback.print_exc()
        return {"success": False, "error": str(e)}


async def main():
    from core.loop import NOVALoop
    from ui.overlay import DummyOverlay

    nova = NOVALoop(tts=None, overlay=DummyOverlay())
    print("NOVA initialized")

    goals = sys.argv[1:] if len(sys.argv) > 1 else [
        "Find all .py files in ~/Downloads/nova and list them",
        "Create a folder called nova_test on the Desktop",
    ]

    for goal in goals:
        await run_goal(nova, goal)
        print()

    nova.cost_tracker.print_report()


if __name__ == "__main__":
    asyncio.run(main())
