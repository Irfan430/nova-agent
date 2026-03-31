"""
NOVA Reverse Engineering Tool
Kali Linux security research — binary analysis, strings, disassembly, tracing
"""
import asyncio
import hashlib
import math
import os
from pathlib import Path
from loguru import logger
from tools.base import BaseTool, ToolResult


class ReverseEngineerTool(BaseTool):
    name = "reveng_tool"

    async def _run_cmd(self, cmd: str, timeout: int = 30, input_data: bytes = None) -> ToolResult:
        """Command চালাও, output return করো"""
        try:
            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.PIPE if input_data else None
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=input_data), timeout=timeout
            )
            out = stdout.decode("utf-8", errors="replace").strip()
            err = stderr.decode("utf-8", errors="replace").strip()
            if proc.returncode == 0:
                return ToolResult(success=True, output=out or err)
            else:
                # Some tools return useful output with non-zero exit
                combined = out or err
                return ToolResult(
                    success=proc.returncode == 0,
                    output=combined,
                    error=err if proc.returncode != 0 else None
                )
        except asyncio.TimeoutError:
            return ToolResult(success=False, error=f"Command timed out after {timeout}s")
        except FileNotFoundError as e:
            return ToolResult(success=False, error=f"Tool not found: {e}. Install with: apt install <tool>")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def analyze_file(self, path: str) -> ToolResult:
        """File type, magic bytes, basic static analysis"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        try:
            info = {}
            # File type
            r = await self._run_cmd(f"file '{path}'")
            info["file_type"] = r.output if r.success else "unknown"
            # File size
            info["size_bytes"] = Path(path).stat().st_size
            # First 16 bytes as hex (magic bytes)
            with open(path, "rb") as f:
                magic = f.read(16)
            info["magic_hex"] = magic.hex()
            info["magic_ascii"] = "".join(chr(b) if 32 <= b < 127 else "." for b in magic)
            # Hashes
            info["md5"] = hashlib.md5(Path(path).read_bytes()).hexdigest()
            info["sha256"] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            # Entropy
            info["entropy"] = round(self._calc_entropy(Path(path).read_bytes()), 3)
            info["packed_likely"] = info["entropy"] > 7.0
            # Check if ELF
            if magic[:4] == b'\x7fELF':
                r2 = await self._run_cmd(f"readelf -h '{path}' 2>/dev/null | head -20")
                info["elf_header"] = r2.output[:500] if r2.success else ""
            return ToolResult(success=True, output=info)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    def _calc_entropy(self, data: bytes) -> float:
        """Shannon entropy calculate করো"""
        if not data:
            return 0.0
        freq = {}
        for b in data:
            freq[b] = freq.get(b, 0) + 1
        length = len(data)
        entropy = 0.0
        for count in freq.values():
            p = count / length
            if p > 0:
                entropy -= p * math.log2(p)
        return entropy

    async def extract_strings(self, path: str, min_len: int = 4) -> ToolResult:
        """Printable strings extract করো"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        result = await self._run_cmd(f"strings -a -n {min_len} '{path}'")
        if result.success and result.output:
            lines = result.output.splitlines()
            # Limit output to first 200 strings
            summary = {
                "total_strings": len(lines),
                "strings": lines[:200],
                "note": f"Showing first 200 of {len(lines)} strings" if len(lines) > 200 else ""
            }
            return ToolResult(success=True, output=summary)
        return result

    async def get_imports(self, binary_path: str) -> ToolResult:
        """Binary imports/exports দেখো"""
        if not Path(binary_path).exists():
            return ToolResult(success=False, error=f"File not found: {binary_path}")
        # Try readelf first (ELF binaries)
        r = await self._run_cmd(f"readelf -d '{binary_path}' 2>/dev/null | grep NEEDED")
        if r.success and r.output:
            return ToolResult(success=True, output={"dynamic_libs": r.output, "tool": "readelf"})
        # Try nm for symbols
        r2 = await self._run_cmd(f"nm -D '{binary_path}' 2>/dev/null | head -100")
        if r2.success:
            return ToolResult(success=True, output={"symbols": r2.output[:2000], "tool": "nm"})
        return ToolResult(success=False, error="Could not read imports. Is this a compiled binary?")

    async def disassemble(self, binary_path: str, function: str = None) -> ToolResult:
        """Binary disassemble করো"""
        if not Path(binary_path).exists():
            return ToolResult(success=False, error=f"File not found: {binary_path}")
        if function:
            cmd = f"objdump -d '{binary_path}' | grep -A 50 '<{function}'"
        else:
            cmd = f"objdump -d '{binary_path}' | head -200"
        result = await self._run_cmd(cmd, timeout=60)
        if result.success:
            return result
        # Try radare2 if objdump fails
        if function:
            r2_cmd = f"r2 -q -c 'aaa; pdf @{function}' '{binary_path}' 2>/dev/null | head -100"
        else:
            r2_cmd = f"r2 -q -c 'aaa; pdf @main' '{binary_path}' 2>/dev/null | head -100"
        return await self._run_cmd(r2_cmd, timeout=60)

    async def run_strace(self, command: str, args: str = "") -> ToolResult:
        """System calls trace করো"""
        full_cmd = f"strace -e trace=all {command} {args} 2>&1 | head -100"
        return await self._run_cmd(full_cmd, timeout=30)

    async def run_ltrace(self, command: str, args: str = "") -> ToolResult:
        """Library calls trace করো"""
        full_cmd = f"ltrace {command} {args} 2>&1 | head -100"
        return await self._run_cmd(full_cmd, timeout=30)

    async def compute_hash(self, path: str) -> ToolResult:
        """MD5, SHA1, SHA256 hash করো"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        try:
            data = Path(path).read_bytes()
            hashes = {
                "md5": hashlib.md5(data).hexdigest(),
                "sha1": hashlib.sha1(data).hexdigest(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "size_bytes": len(data)
            }
            return ToolResult(success=True, output=hashes)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def check_entropy(self, path: str) -> ToolResult:
        """Entropy check — packed/encrypted কিনা দেখো"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        try:
            data = Path(path).read_bytes()
            entropy = self._calc_entropy(data)
            result = {
                "entropy": round(entropy, 4),
                "max_possible": 8.0,
                "assessment": (
                    "Likely packed/encrypted (entropy > 7.0)" if entropy > 7.0 else
                    "Possibly compressed (entropy 6-7)" if entropy > 6.0 else
                    "Normal binary or text (entropy < 6)"
                ),
                "packed_likely": entropy > 7.0
            }
            return ToolResult(success=True, output=result)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def extract_archive(self, path: str, dest: str = "/tmp") -> ToolResult:
        """Archive extract করো (zip, tar, 7z, etc.)"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        ext = Path(path).suffix.lower()
        os.makedirs(dest, exist_ok=True)
        if ext in [".zip"]:
            cmd = f"unzip -o '{path}' -d '{dest}'"
        elif ext in [".tar", ".gz", ".bz2", ".xz", ".tgz"]:
            cmd = f"tar -xf '{path}' -C '{dest}'"
        elif ext in [".7z"]:
            cmd = f"7z x '{path}' -o'{dest}' -y"
        elif ext in [".rar"]:
            cmd = f"unrar x '{path}' '{dest}/'"
        else:
            # Try binwalk for unknown formats
            cmd = f"binwalk -e '{path}' --directory='{dest}'"
        return await self._run_cmd(cmd, timeout=60)

    async def find_urls_in_binary(self, path: str) -> ToolResult:
        """Binary থেকে URLs এবং IPs extract করো"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        # Extract strings then grep for URLs and IPs
        r = await self._run_cmd(
            f"strings '{path}' | grep -E '(https?://|ftp://|[0-9]{{1,3}}\\.[0-9]{{1,3}}\\.[0-9]{{1,3}}\\.[0-9]{{1,3}})'",
        )
        if r.success:
            lines = r.output.splitlines()[:50]
            return ToolResult(success=True, output={"found": lines, "count": len(lines)})
        return ToolResult(success=True, output={"found": [], "count": 0})

    async def hexdump(self, path: str, offset: int = 0, length: int = 256) -> ToolResult:
        """Hex dump দেখো"""
        if not Path(path).exists():
            return ToolResult(success=False, error=f"File not found: {path}")
        cmd = f"xxd -s {offset} -l {length} '{path}'"
        return await self._run_cmd(cmd)

    async def run_yara(self, rules_file: str, target: str) -> ToolResult:
        """YARA rules দিয়ে scan করো"""
        if not Path(rules_file).exists():
            return ToolResult(success=False, error=f"Rules file not found: {rules_file}")
        if not Path(target).exists():
            return ToolResult(success=False, error=f"Target not found: {target}")
        return await self._run_cmd(f"yara '{rules_file}' '{target}'", timeout=60)
