"""
NOVA Computer Tool
PyAutoGUI দিয়ে screen control
Cross-platform: Linux (xdotool/xclip), macOS (pbcopy/osascript), Windows (pyperclip)
"""
import asyncio
import base64
import io
import os
import platform
import re
import subprocess
from typing import Optional, Tuple
from loguru import logger
from tools.base import BaseTool, ToolResult

_PLATFORM = platform.system()  # 'Linux', 'Darwin', 'Windows'

# Lazy imports — only load when first used (requires install.py to have run)
_pyautogui = None
_mss = None
_Image = None
_SUPPORTED_BROWSERS = {
    "chromium": ["chromium", "chrome", "google-chrome"],
    "chrome": ["chrome", "google-chrome", "chromium"],
    "firefox": ["firefox"],
    "edge": ["edge", "microsoft-edge", "msedge"],
    "brave": ["brave"],
    "webkit": ["webkit", "safari"],
}


def _get_pyautogui():
    global _pyautogui
    if _pyautogui is None:
        try:
            import pyautogui as _pag
            _pag.FAILSAFE = True
            _pag.PAUSE = 0.1
            _pyautogui = _pag
        except ImportError as e:
            raise RuntimeError("pyautogui not installed. Run: python install.py") from e
    return _pyautogui


def _get_mss():
    global _mss
    if _mss is None:
        try:
            import mss as _m
            _mss = _m
        except ImportError as e:
            raise RuntimeError("mss not installed. Run: python install.py") from e
    return _mss


def _get_image():
    global _Image
    if _Image is None:
        try:
            from PIL import Image as _Img
            _Image = _Img
        except ImportError as e:
            raise RuntimeError("Pillow not installed. Run: python install.py") from e
    return _Image


class ComputerTool(BaseTool):
    name = "computer_tool"

    def __init__(self):
        self._screenshot_lock = asyncio.Lock()
        self._preferred_backend: str | None = None

    async def screenshot(self) -> ToolResult:
        """স্ক্রিনশট নাও, base64 return করো (mss primary, scrot/import fallback)"""
        async with self._screenshot_lock:
            try:
                if self._preferred_backend not in {None, "mss"}:
                    return await self._screenshot_fallback(preferred_only=True)
                mss_mod = _get_mss()
                Image = _get_image()
                with mss_mod.mss() as sct:
                    monitor = sct.monitors[0]
                    img = sct.grab(monitor)
                    pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
                    buf = io.BytesIO()
                    pil_img.save(buf, format="PNG")
                    b64 = base64.b64encode(buf.getvalue()).decode()
                    self._preferred_backend = "mss"
                    return ToolResult(success=True, output=b64)
            except Exception as mss_err:
                logger.debug(f"mss screenshot failed ({mss_err}), trying fallbacks")
                return await self._screenshot_fallback()

    def _linux_fallback_commands(self, tmp: str) -> list[tuple[str, list[str], str | None]]:
        xwd_tmp = tmp.replace(".png", ".xwd")
        return [
            ("spectacle", ["spectacle", "-b", "-n", "-o", tmp], None),
            ("import", ["import", "-window", "root", tmp], None),
            ("xwd", ["xwd", "-root", "-silent", "-out", xwd_tmp], xwd_tmp),
        ]

    def _validate_png(self, path: str) -> bool:
        try:
            if not os.path.exists(path) or os.path.getsize(path) <= 0:
                return False
            Image = _get_image()
            with Image.open(path) as img:
                img.verify()
            return True
        except Exception:
            return False

    async def _screenshot_fallback(self, preferred_only: bool = False) -> ToolResult:
        """Fallback screenshot via scrot/import/screencapture"""
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            tmp = f.name
        try:
            commands: list[tuple[str, list[str], str | None]] = []
            if _PLATFORM == "Linux":
                commands = self._linux_fallback_commands(tmp)
            elif _PLATFORM == "Darwin":
                commands = [("screencapture", ["screencapture", "-x", tmp], None)]
            elif _PLATFORM == "Windows":
                commands = [(
                    "powershell",
                    ["powershell", "-command",
                     f'Add-Type -AssemblyName System.Windows.Forms; '
                     f'[System.Windows.Forms.Screen]::PrimaryScreen | ForEach-Object {{'
                     f'$bmp = New-Object System.Drawing.Bitmap($_.Bounds.Width, $_.Bounds.Height); '
                     f'$g = [System.Drawing.Graphics]::FromImage($bmp); '
                     f'$g.CopyFromScreen($_.Bounds.Location, [System.Drawing.Point]::Empty, $_.Bounds.Size); '
                     f'$bmp.Save("{tmp}")}}'],
                    None,
                )]

            if preferred_only and self._preferred_backend:
                commands = [item for item in commands if item[0] == self._preferred_backend]

            for backend, cmd, aux_path in commands:
                try:
                    result = subprocess.run(cmd, capture_output=True, timeout=10)
                    if result.returncode != 0:
                        continue
                    png_tmp = tmp
                    if aux_path and os.path.exists(aux_path):
                        subprocess.run(["convert", aux_path, png_tmp], capture_output=True, timeout=5)
                    if self._validate_png(png_tmp):
                        with open(png_tmp, "rb") as f:
                            b64 = base64.b64encode(f.read()).decode()
                        self._preferred_backend = backend
                        logger.debug(f"Screenshot via {backend}")
                        return ToolResult(success=True, output=b64)
                except (FileNotFoundError, subprocess.TimeoutExpired):
                    continue

            if _PLATFORM != "Linux" or os.getenv("NOVA_ENABLE_PIL_IMAGEGRAB") == "1":
                try:
                    from PIL import ImageGrab
                    import io as _io
                    pil_img = ImageGrab.grab()
                    buf = _io.BytesIO()
                    pil_img.save(buf, format="PNG")
                    b64 = base64.b64encode(buf.getvalue()).decode()
                    self._preferred_backend = "pil_imagegrab"
                    logger.debug("Screenshot via PIL ImageGrab")
                    return ToolResult(success=True, output=b64)
                except Exception as pil_err:
                    logger.debug(f"PIL ImageGrab failed: {pil_err}")

            return ToolResult(success=False, error="Screenshot failed: no stable backend found")
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            xwd_tmp = tmp.replace(".png", ".xwd")
            if os.path.exists(xwd_tmp):
                try:
                    os.unlink(xwd_tmp)
                except OSError:
                    pass

    async def click(self, x: int, y: int, button: str = "left") -> ToolResult:
        try:
            pyautogui = _get_pyautogui()
            await asyncio.sleep(0.1)
            pyautogui.click(x, y, button=button)
            logger.debug(f"Clicked ({x},{y}) {button}")
            return ToolResult(success=True, output=f"Clicked ({x},{y}) {button}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def double_click(self, x: int, y: int) -> ToolResult:
        try:
            _get_pyautogui().doubleClick(x, y)
            return ToolResult(success=True, output=f"Double clicked ({x},{y})")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def right_click(self, x: int, y: int) -> ToolResult:
        try:
            _get_pyautogui().rightClick(x, y)
            return ToolResult(success=True, output=f"Right clicked ({x},{y})")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def drag(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> ToolResult:
        try:
            pyautogui = _get_pyautogui()
            pyautogui.moveTo(x1, y1)
            pyautogui.dragTo(x2, y2, duration=duration, button="left")
            return ToolResult(success=True, output=f"Dragged ({x1},{y1}) → ({x2},{y2})")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def type_text(self, text: str, interval: float = 0.05) -> ToolResult:
        """Unicode-safe typing — Bengali সহ সব ভাষা support করে (cross-platform)"""
        try:
            if _PLATFORM == "Linux":
                # Try xdotool first (supports full Unicode including Bengali)
                result = subprocess.run(
                    ["xdotool", "type", "--clearmodifiers",
                     "--delay", str(int(interval * 1000)), "--", text],
                    capture_output=True, text=True, timeout=30
                )
                if result.returncode == 0:
                    logger.debug(f"Typed via xdotool: {text[:50]}")
                    return ToolResult(success=True, output=f"Typed: {text[:50]}")

                # Fallback: clipboard paste via xclip
                logger.debug("xdotool failed, falling back to xclip clipboard paste")
                try:
                    proc = subprocess.Popen(
                        ["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE
                    )
                    proc.communicate(text.encode("utf-8"))
                    await asyncio.sleep(0.1)
                    _get_pyautogui().hotkey("ctrl", "v")
                    return ToolResult(success=True, output=f"Typed (xclip): {text[:50]}")
                except FileNotFoundError:
                    pass

            elif _PLATFORM == "Darwin":
                # macOS: pbcopy + Cmd+V
                proc = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
                proc.communicate(text.encode("utf-8"))
                await asyncio.sleep(0.1)
                _get_pyautogui().hotkey("command", "v")
                return ToolResult(success=True, output=f"Typed (pbcopy): {text[:50]}")

            elif _PLATFORM == "Windows":
                # Windows: pyperclip + Ctrl+V
                try:
                    import pyperclip
                    pyperclip.copy(text)
                    await asyncio.sleep(0.1)
                    _get_pyautogui().hotkey("ctrl", "v")
                    return ToolResult(success=True, output=f"Typed (pyperclip): {text[:50]}")
                except ImportError:
                    pass

            # Final fallback: pyautogui (ASCII only)
            logger.warning("Unicode typing fallback to pyautogui (ASCII only)")
            _get_pyautogui().typewrite(text, interval=interval)
            return ToolResult(success=True, output=f"Typed (ascii): {text[:50]}")

        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def press_key(self, *keys: str, key: str = None, keys_list: list = None) -> ToolResult:
        """Hotkeys. Supports: press_key('ctrl','c') OR press_key(key='return') OR press_key(keys_list=['ctrl','c'])"""
        try:
            pyautogui = _get_pyautogui()
            # Normalize all calling conventions
            if keys_list:
                actual_keys = keys_list
            elif key:
                actual_keys = [key]
            elif keys:
                actual_keys = list(keys)
            else:
                return ToolResult(success=False, error="No keys provided")

            if len(actual_keys) == 1:
                pyautogui.press(actual_keys[0])
            else:
                pyautogui.hotkey(*actual_keys)
            logger.debug(f"Pressed: {'+'.join(actual_keys)}")
            return ToolResult(success=True, output=f"Pressed: {'+'.join(actual_keys)}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def scroll(self, x: int, y: int, clicks: int = 3, direction: str = "up") -> ToolResult:
        try:
            pyautogui = _get_pyautogui()
            pyautogui.moveTo(x, y)
            if direction in {"left", "right"}:
                amount = clicks if direction == "right" else -clicks
                if hasattr(pyautogui, "hscroll"):
                    pyautogui.hscroll(amount)
                else:
                    pyautogui.scroll(amount)
            else:
                amount = clicks if direction == "up" else -clicks
                pyautogui.scroll(amount)
            return ToolResult(success=True, output=f"Scrolled {direction} {clicks} at ({x},{y})")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def move(self, x: int, y: int) -> ToolResult:
        try:
            _get_pyautogui().moveTo(x, y)
            return ToolResult(success=True, output=f"Moved to ({x},{y})")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_screen_size(self) -> ToolResult:
        try:
            w, h = _get_pyautogui().size()
            return ToolResult(success=True, output={"width": w, "height": h})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_active_window_title(self) -> ToolResult:
        """Cross-platform active window title"""
        try:
            if _PLATFORM == "Linux":
                result = subprocess.run(
                    ["xdotool", "getactivewindow", "getwindowname"],
                    capture_output=True, text=True, timeout=5
                )
                return ToolResult(success=True, output=result.stdout.strip())
            elif _PLATFORM == "Darwin":
                result = subprocess.run(
                    ["osascript", "-e",
                     'tell application "System Events" to get name of first process whose frontmost is true'],
                    capture_output=True, text=True, timeout=5
                )
                return ToolResult(success=True, output=result.stdout.strip())
            elif _PLATFORM == "Windows":
                try:
                    import ctypes
                    hwnd = ctypes.windll.user32.GetForegroundWindow()
                    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                    buf = ctypes.create_unicode_buffer(length + 1)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
                    return ToolResult(success=True, output=buf.value)
                except Exception as e:
                    return ToolResult(success=False, error=str(e))
            return ToolResult(success=False, error=f"Unsupported platform: {_PLATFORM}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def focus_window(self, title_pattern: str) -> ToolResult:
        """Cross-platform window focus"""
        try:
            if _PLATFORM == "Linux":
                subprocess.run(
                    ["xdotool", "search", "--name", title_pattern, "windowactivate"],
                    capture_output=True, timeout=5
                )
            elif _PLATFORM == "Darwin":
                subprocess.run(
                    ["osascript", "-e",
                     f'tell application "{title_pattern}" to activate'],
                    capture_output=True, timeout=5
                )
            elif _PLATFORM == "Windows":
                import subprocess as sp
                sp.run(
                    ["powershell", "-command",
                     f'(Get-Process | Where-Object {{$_.MainWindowTitle -like "*{title_pattern}*"}}).MainWindowHandle | ForEach-Object {{[void][System.Runtime.InteropServices.Marshal]::GetFunctionPointerForDelegate((Add-Type -Name Win32 -Namespace Win32 -PassThru -MemberDefinition "")::SetForegroundWindow($_))}}'],
                    capture_output=True, timeout=5
                )
            return ToolResult(success=True, output=f"Focused: {title_pattern}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    def _normalize_browser_name(self, value: str | None) -> str:
        lowered = (value or "").strip().lower()
        for canonical, aliases in _SUPPORTED_BROWSERS.items():
            if lowered == canonical or lowered in aliases:
                return canonical
        return ""

    def _detect_browser_from_text(self, text: str) -> str:
        lowered = (text or "").lower()
        for canonical, aliases in _SUPPORTED_BROWSERS.items():
            if any(alias in lowered for alias in aliases):
                return canonical
        return ""

    async def list_windows(self) -> ToolResult:
        try:
            windows = []
            if _PLATFORM == "Linux":
                try:
                    result = subprocess.run(
                        ["wmctrl", "-lx"],
                        capture_output=True, text=True, timeout=5
                    )
                    if result.returncode == 0:
                        for line in result.stdout.splitlines():
                            parts = line.split(None, 4)
                            if len(parts) < 5:
                                continue
                            win_id, _, wm_class, _, title = parts
                            windows.append({
                                "id": win_id,
                                "title": title.strip(),
                                "wm_class": wm_class.strip(),
                                "browser": self._detect_browser_from_text(f"{wm_class} {title}"),
                            })
                        return ToolResult(success=True, output=windows)
                except FileNotFoundError:
                    pass
                result = subprocess.run(
                    ["xdotool", "search", "--onlyvisible", "--name", ".*"],
                    capture_output=True, text=True, timeout=5
                )
                if result.returncode != 0:
                    return ToolResult(success=True, output=[])
                for win_id in [line.strip() for line in result.stdout.splitlines() if line.strip()]:
                    title = subprocess.run(
                        ["xdotool", "getwindowname", win_id],
                        capture_output=True, text=True, timeout=3
                    ).stdout.strip()
                    windows.append({
                        "id": win_id,
                        "title": title,
                        "wm_class": "",
                        "browser": self._detect_browser_from_text(title),
                    })
                return ToolResult(success=True, output=windows)

            active = await self.get_active_window_title()
            if active.success and active.output:
                return ToolResult(success=True, output=[{
                    "id": "",
                    "title": str(active.output),
                    "wm_class": "",
                    "browser": self._detect_browser_from_text(str(active.output)),
                }])
            return ToolResult(success=True, output=[])
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def find_browser_window(self, preferred_browser: str = "") -> ToolResult:
        try:
            preferred = self._normalize_browser_name(preferred_browser)
            windows_result = await self.list_windows()
            windows = windows_result.output if windows_result.success and isinstance(windows_result.output, list) else []
            if not windows:
                active = await self.get_active_window_title()
                active_title = str(active.output or "")
                active_browser = self._detect_browser_from_text(active_title)
                if active_browser and (not preferred or active_browser == preferred):
                    return ToolResult(success=True, output={
                        "found": True,
                        "browser": active_browser,
                        "title": active_title,
                        "matched_preference": True,
                    })
                return ToolResult(success=True, output={"found": False})

            if preferred:
                for window in windows:
                    if window.get("browser") == preferred:
                        return ToolResult(success=True, output={
                            "found": True,
                            "browser": preferred,
                            "title": window.get("title", ""),
                            "window_id": window.get("id", ""),
                            "matched_preference": True,
                        })
            for window in windows:
                if window.get("browser"):
                    return ToolResult(success=True, output={
                        "found": True,
                        "browser": window.get("browser", ""),
                        "title": window.get("title", ""),
                        "window_id": window.get("id", ""),
                        "matched_preference": not preferred or window.get("browser") == preferred,
                    })
            return ToolResult(success=True, output={"found": False})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def focus_browser_window(self, preferred_browser: str = "", title: str = "") -> ToolResult:
        try:
            window = await self.find_browser_window(preferred_browser=preferred_browser)
            data = window.output if window.success and isinstance(window.output, dict) else {}
            target_title = title or data.get("title", "")
            if not target_title:
                return ToolResult(success=False, error="No browser window found to focus")
            if _PLATFORM == "Linux":
                window_id = data.get("window_id", "")
                if window_id:
                    try:
                        subprocess.run(["wmctrl", "-ia", window_id], capture_output=True, timeout=5)
                        return ToolResult(success=True, output=f"Focused browser window: {target_title}")
                    except FileNotFoundError:
                        pass
            return await self.focus_window(re.sub(r"([\\[\\]\\(\\)\\{\\}\\+\\*\\?\\|\\^\\$])", r"\\\\\\1", target_title))
        except Exception as e:
            return ToolResult(success=False, error=str(e))
