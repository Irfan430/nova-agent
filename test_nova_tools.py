
import asyncio
import os
import sys
from loguru import logger

# Add current directory to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from tools.computer import ComputerTool
from tools.browser import BrowserTool
from tools.system import SystemTool

async def test_tools():
    print("Testing ComputerTool...")
    computer = ComputerTool()
    try:
        # Screenshot might fail in headless environment without X11, but let's try
        res = await computer.screenshot()
        print(f"Screenshot success: {res.success}")
        if not res.success:
            print(f"Screenshot error: {res.error}")
    except Exception as e:
        print(f"ComputerTool failed: {e}")

    print("\nTesting SystemTool...")
    system = SystemTool()
    try:
        res = await system.get_system_info()
        print(f"System Info: {res.output}")
        res = await system.get_cpu_usage()
        print(f"CPU Usage: {res.output}")
    except Exception as e:
        print(f"SystemTool failed: {e}")

    print("\nTesting BrowserTool...")
    # Force headless for sandbox
    browser = BrowserTool(headless_override=True)
    try:
        # Try to open a page
        res = await browser.execute("navigate", url="https://www.google.com")
        print(f"Navigate success: {res.success}")
        if res.success:
            res = await browser.execute("get_screenshot")
            print(f"Browser Screenshot success: {res.success}")
    except Exception as e:
        print(f"BrowserTool failed: {e}")
    finally:
        # Cleanup browser if needed (though BrowserTool might not have explicit close in this version)
        pass

if __name__ == "__main__":
    asyncio.run(test_tools())
