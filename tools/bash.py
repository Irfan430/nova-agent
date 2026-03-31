"""
NOVA Bash Tool
Shell command execution with safety checks
Cross-platform: Linux/macOS use bash, Windows uses cmd
"""
import asyncio
import os
import platform
import signal
import subprocess
from typing import Optional
from loguru import logger
from tools.base import BaseTool, ToolResult

_PLATFORM = platform.system()  # 'Linux', 'Darwin', 'Windows'

DANGEROUS_PATTERNS = [
    "rm -rf /", "rm -rf ~", "mkfs", "dd if=",
    ":(){:|:&};:", "chmod -R 777 /", "chown -R",
    "format c:", "del /f /s /q c:\\",  # Windows dangerous
]


class BashTool(BaseTool):
    name = "bash_tool"
    _background_procs: dict = {}

    def _is_dangerous(self, cmd: str) -> bool:
        return any(p in cmd.lower() for p in [p.lower() for p in DANGEROUS_PATTERNS])

    def __init__(self):
        self._active_proc = None

    def _spawn_kwargs(self) -> dict:
        if _PLATFORM == "Windows":
            return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        return {"preexec_fn": os.setsid}

    async def _terminate_proc(self, proc) -> None:
        if not proc or proc.returncode is not None:
            return
        try:
            if _PLATFORM == "Windows":
                proc.kill()
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            proc.kill()
        try:
            await proc.communicate()
        except Exception:
            pass

    async def run(self, command: str, timeout: int = 30) -> ToolResult:
        """Command run করো, output return করো"""
        if self._is_dangerous(command):
            logger.warning(f"Blocked dangerous command: {command[:80]}")
            return ToolResult(
                success=False,
                error=f"BLOCKED: Dangerous command detected: {command}"
            )
        logger.debug(f"Running: {command[:80]}")
        proc = None
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **self._spawn_kwargs(),
            )
            self._active_proc = proc
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
            result = ToolResult(
                success=proc.returncode == 0,
                output={
                    "stdout": stdout.decode(errors="replace"),
                    "stderr": stderr.decode(errors="replace"),
                    "exit_code": proc.returncode
                },
                error=stderr.decode(errors="replace") if proc.returncode != 0 else None
            )
            if not result.success:
                logger.warning(f"Command failed (exit {proc.returncode}): {command[:60]}")
            return result
        except asyncio.TimeoutError:
            await self._terminate_proc(proc)
            logger.error(f"Command timed out after {timeout}s: {command[:60]}")
            return ToolResult(success=False, error=f"Timeout after {timeout}s")
        except asyncio.CancelledError:
            await self._terminate_proc(proc)
            logger.warning(f"Command cancelled: {command[:60]}")
            raise
        except Exception as e:
            logger.error(f"Command error: {e}")
            return ToolResult(success=False, error=str(e))
        finally:
            self._active_proc = None

    async def run_background(self, command: str) -> ToolResult:
        """Background-এ run করো, pid return করো"""
        if self._is_dangerous(command):
            logger.warning(f"Blocked dangerous background command: {command[:80]}")
            return ToolResult(
                success=False,
                error=f"BLOCKED: Dangerous command detected: {command}"
            )
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **self._spawn_kwargs(),
            )
            self._background_procs[proc.pid] = proc
            logger.info(f"Background process started: PID={proc.pid} cmd={command[:60]}")
            return ToolResult(success=True, output={"pid": proc.pid})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_output(self, pid: int) -> ToolResult:
        proc = self._background_procs.get(pid)
        if not proc:
            return ToolResult(success=False, error=f"PID {pid} not found")
        if proc.returncode is None:
            return ToolResult(success=True, output={"status": "running", "pid": pid})
        try:
            stdout, stderr = await proc.communicate()
            return ToolResult(success=True, output={
                "stdout": stdout.decode(errors="replace"),
                "stderr": stderr.decode(errors="replace"),
                "exit_code": proc.returncode
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def kill(self, pid_or_name: str) -> ToolResult:
        try:
            if str(pid_or_name).isdigit():
                result = await self.run(f"kill {pid_or_name}")
            else:
                result = await self.run(f"pkill -f '{pid_or_name}'")
            return result
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def cancel_current(self) -> ToolResult:
        proc = self._active_proc
        if not proc or proc.returncode is not None:
            return ToolResult(success=True, output="No active foreground process")
        await self._terminate_proc(proc)
        return ToolResult(success=True, output="Active foreground process cancelled")

    async def which(self, program: str) -> ToolResult:
        """Cross-platform: 'where' on Windows, 'which' on Unix"""
        try:
            cmd = f"where {program}" if _PLATFORM == "Windows" else f"which {program}"
            result = await self.run(cmd)
            exists = result.success and result.output.get("stdout", "").strip() != ""
            return ToolResult(success=True, output={
                "exists": exists,
                "path": result.output.get("stdout", "").strip().split("\n")[0] if exists else None
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    @property
    def platform(self) -> str:
        return _PLATFORM
