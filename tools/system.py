"""
NOVA System Tool
OS-level operations via psutil + platform APIs
Cross-platform: Linux (xclip/notify-send/amixer), macOS (pbcopy/osascript), Windows (clip/powershell)
"""
import asyncio
import base64
import io
import os
import subprocess
import platform
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
import psutil
from loguru import logger
from tools.base import BaseTool, ToolResult

_PLATFORM = platform.system()  # 'Linux', 'Darwin', 'Windows'


class SystemTool(BaseTool):
    name = "system_tool"

    # === Process Management ===

    async def get_processes(self) -> ToolResult:
        try:
            procs = []
            for p in psutil.process_iter(["pid", "name", "status", "cpu_percent", "memory_percent"]):
                try:
                    procs.append(p.info)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            return ToolResult(success=True, output=procs)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def kill_process(self, pid_or_name: str) -> ToolResult:
        try:
            if str(pid_or_name).isdigit():
                p = psutil.Process(int(pid_or_name))
                p.terminate()
                logger.info(f"Terminated PID {pid_or_name}")
                return ToolResult(success=True, output=f"Killed PID {pid_or_name}")
            else:
                killed = []
                for p in psutil.process_iter(["pid", "name"]):
                    try:
                        if pid_or_name.lower() in p.info["name"].lower():
                            p.terminate()
                            killed.append(p.info["pid"])
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                logger.info(f"Killed processes: {killed}")
                return ToolResult(success=True, output=f"Killed: {killed}")
        except psutil.NoSuchProcess as e:
            return ToolResult(success=False, error=f"Process not found: {e}")
        except Exception as e:
            logger.error(f"Kill process failed: {e}")
            return ToolResult(success=False, error=str(e))

    # === System Info ===

    async def get_disk_usage(self, path: str = "/") -> ToolResult:
        try:
            usage = psutil.disk_usage(path)
            return ToolResult(success=True, output={
                "total_gb": round(usage.total / 1e9, 2),
                "used_gb": round(usage.used / 1e9, 2),
                "free_gb": round(usage.free / 1e9, 2),
                "percent": usage.percent
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_memory_usage(self) -> ToolResult:
        try:
            mem = psutil.virtual_memory()
            return ToolResult(success=True, output={
                "total_gb": round(mem.total / 1e9, 2),
                "available_gb": round(mem.available / 1e9, 2),
                "percent": mem.percent
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_cpu_usage(self) -> ToolResult:
        try:
            percent = psutil.cpu_percent(interval=1)
            return ToolResult(success=True, output={
                "percent": percent,
                "cores": psutil.cpu_count()
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_battery(self) -> ToolResult:
        try:
            battery = psutil.sensors_battery()
            if not battery:
                return ToolResult(success=True, output={"available": False})
            return ToolResult(success=True, output={
                "percent": battery.percent,
                "charging": battery.power_plugged,
                "time_left_min": round(battery.secsleft / 60) if battery.secsleft > 0 else None
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_system_info(self) -> ToolResult:
        try:
            return ToolResult(success=True, output={
                "os": platform.system(),
                "os_version": platform.version(),
                "architecture": platform.machine(),
                "hostname": platform.node(),
                "python": platform.python_version()
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Clipboard (cross-platform) ===

    async def get_clipboard(self) -> ToolResult:
        """Cross-platform clipboard read"""
        try:
            if _PLATFORM == "Darwin":
                result = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5)
                return ToolResult(success=True, output=result.stdout)
            elif _PLATFORM == "Windows":
                result = subprocess.run(
                    ["powershell", "-command", "Get-Clipboard"],
                    capture_output=True, text=True, timeout=5
                )
                return ToolResult(success=True, output=result.stdout.rstrip("\n"))
            else:  # Linux
                result = subprocess.run(
                    ["xclip", "-selection", "clipboard", "-o"],
                    capture_output=True, text=True, timeout=5
                )
                if result.returncode != 0:
                    result = subprocess.run(
                        ["xsel", "--clipboard", "--output"],
                        capture_output=True, text=True, timeout=5
                    )
                return ToolResult(success=True, output=result.stdout)
        except FileNotFoundError as e:
            return ToolResult(success=False, error=f"Clipboard tool not found: {e}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def set_clipboard(self, text: str) -> ToolResult:
        """Cross-platform clipboard write"""
        try:
            if _PLATFORM == "Darwin":
                proc = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
                proc.communicate(text.encode())
                return ToolResult(success=True, output="Clipboard set")
            elif _PLATFORM == "Windows":
                proc = subprocess.Popen(["clip"], stdin=subprocess.PIPE)
                proc.communicate(text.encode("utf-16-le"))
                return ToolResult(success=True, output="Clipboard set")
            else:  # Linux
                try:
                    proc = subprocess.Popen(["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE)
                    proc.communicate(text.encode())
                    return ToolResult(success=True, output="Clipboard set")
                except FileNotFoundError:
                    proc = subprocess.Popen(["xsel", "--clipboard", "--input"], stdin=subprocess.PIPE)
                    proc.communicate(text.encode())
                    return ToolResult(success=True, output="Clipboard set (xsel)")
        except FileNotFoundError as e:
            return ToolResult(success=False, error=f"Clipboard tool not found: {e}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Notifications (cross-platform) ===

    async def send_notification(self, title: str, message: str) -> ToolResult:
        """Cross-platform desktop notification"""
        try:
            if _PLATFORM == "Darwin":
                script = f'display notification "{message}" with title "{title}"'
                subprocess.run(["osascript", "-e", script], timeout=5, capture_output=True)
            elif _PLATFORM == "Windows":
                ps_script = (
                    f'[void][System.Reflection.Assembly]::LoadWithPartialName("System.Windows.Forms");'
                    f'$notify = New-Object System.Windows.Forms.NotifyIcon;'
                    f'$notify.Icon = [System.Drawing.SystemIcons]::Information;'
                    f'$notify.Visible = $true;'
                    f'$notify.ShowBalloonTip(5000, "{title}", "{message}", '
                    f'[System.Windows.Forms.ToolTipIcon]::None)'
                )
                subprocess.run(["powershell", "-command", ps_script],
                               timeout=10, capture_output=True)
            else:  # Linux
                subprocess.run(["notify-send", title, message], timeout=5, capture_output=True)
            logger.debug(f"Notification sent: {title}")
            return ToolResult(success=True, output=f"Notification sent: {title}")
        except FileNotFoundError as e:
            return ToolResult(success=False, error=f"Notification tool not found: {e}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Network ===

    async def get_network_interfaces(self) -> ToolResult:
        try:
            interfaces = {}
            for name, addrs in psutil.net_if_addrs().items():
                interfaces[name] = [
                    {"family": str(addr.family), "address": addr.address}
                    for addr in addrs
                ]
            return ToolResult(success=True, output=interfaces)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_network_info(self) -> ToolResult:
        """IP, wifi, active connections"""
        try:
            info = {
                "interfaces": {},
                "connections": [],
                "hostname": platform.node()
            }
            # Interfaces with IPs
            for name, addrs in psutil.net_if_addrs().items():
                for addr in addrs:
                    if addr.family.name == "AF_INET":
                        info["interfaces"][name] = addr.address

            # Active connections (established only)
            conns = psutil.net_connections(kind="inet")
            established = [c for c in conns if c.status == "ESTABLISHED"]
            info["connections"] = [
                {"local": f"{c.laddr.ip}:{c.laddr.port}",
                 "remote": f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else ""}
                for c in established[:20]
            ]
            info["connection_count"] = len(established)
            return ToolResult(success=True, output=info)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Volume (cross-platform) ===

    async def set_volume(self, level: int) -> ToolResult:
        """Cross-platform volume control (0-100)"""
        try:
            if not (0 <= level <= 100):
                return ToolResult(success=False, error=f"Volume must be 0-100, got {level}")
            if _PLATFORM == "Darwin":
                subprocess.run(
                    ["osascript", "-e", f"set volume output volume {level}"],
                    capture_output=True, timeout=5
                )
            elif _PLATFORM == "Windows":
                try:
                    subprocess.run(["nircmd", "setsysvolume", str(int(level * 655.35))],
                                   capture_output=True, timeout=5)
                except FileNotFoundError:
                    ps = (f'$vol = [Math]::Round({level}/100.0 * 65535); '
                          f'(New-Object -ComObject WScript.Shell).SendKeys([char]173)')
                    subprocess.run(["powershell", "-command", ps],
                                   capture_output=True, timeout=5)
            else:  # Linux
                subprocess.run(["amixer", "sset", "Master", f"{level}%"],
                               capture_output=True, timeout=5)
            logger.info(f"Volume set to {level}%")
            return ToolResult(success=True, output=f"Volume set to {level}%")
        except FileNotFoundError as e:
            return ToolResult(success=False, error=f"Volume control tool not found: {e}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Terminal (cross-platform) ===

    async def open_terminal(self) -> ToolResult:
        """Open a terminal emulator (cross-platform)"""
        try:
            if _PLATFORM == "Darwin":
                subprocess.Popen(["open", "-a", "Terminal"], start_new_session=True)
                return ToolResult(success=True, output="Opened Terminal.app")
            elif _PLATFORM == "Windows":
                for term in ["wt", "powershell", "cmd"]:
                    try:
                        subprocess.Popen([term], start_new_session=True)
                        return ToolResult(success=True, output=f"Opened {term}")
                    except FileNotFoundError:
                        continue
                return ToolResult(success=False, error="No terminal found")
            else:  # Linux
                terminals = ["xterm", "gnome-terminal", "xfce4-terminal",
                             "konsole", "lxterminal", "mate-terminal"]
                for term in terminals:
                    try:
                        subprocess.Popen([term], start_new_session=True)
                        logger.info(f"Opened terminal: {term}")
                        return ToolResult(success=True, output=f"Opened terminal: {term}")
                    except FileNotFoundError:
                        continue
                return ToolResult(success=False, error="No terminal emulator found")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Screenshot Save ===

    async def take_screenshot(self, save_path: str = "") -> ToolResult:
        """Screenshot নাও এবং file-এ save করো"""
        try:
            import mss
            from PIL import Image

            save_dir = Path("./data/screenshots")
            save_dir.mkdir(parents=True, exist_ok=True)

            if not save_path:
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                save_path = str(save_dir / f"screenshot_{ts}.png")

            with mss.mss() as sct:
                monitor = sct.monitors[0]
                img = sct.grab(monitor)
                pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
                pil_img.save(save_path, format="PNG")

            logger.info(f"Screenshot saved: {save_path}")
            return ToolResult(success=True, output=f"Screenshot saved: {save_path}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Download File ===

    async def download_file(self, url: str, save_path: str = "") -> ToolResult:
        """URL থেকে file download করো"""
        try:
            import httpx

            if not save_path:
                from urllib.parse import urlparse
                parsed = urlparse(url)
                filename = os.path.basename(parsed.path) or "download"
                save_dir = Path("./data/downloads")
                save_dir.mkdir(parents=True, exist_ok=True)
                save_path = str(save_dir / filename)

            async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                Path(save_path).parent.mkdir(parents=True, exist_ok=True)
                Path(save_path).write_bytes(resp.content)

            size = Path(save_path).stat().st_size
            logger.info(f"Downloaded {url} → {save_path} ({size} bytes)")
            return ToolResult(success=True, output={
                "path": save_path, "size_bytes": size, "url": url
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Environment ===

    async def get_env(self, key: str) -> ToolResult:
        return ToolResult(success=True, output=os.environ.get(key))
