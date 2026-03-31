"""
NOVA File Tool
File system operations
"""
import asyncio
import aiofiles
import shutil
import zipfile
from pathlib import Path
from typing import Optional
from loguru import logger
from tools.base import BaseTool, ToolResult


class FileTool(BaseTool):
    name = "file_tool"

    async def read(self, path: str) -> ToolResult:
        try:
            async with aiofiles.open(path, "r", encoding="utf-8", errors="replace") as f:
                content = await f.read()
            logger.debug(f"Read {path} ({len(content)} chars)")
            return ToolResult(success=True, output=content)
        except FileNotFoundError:
            return ToolResult(success=False, error=f"File not found: {path}")
        except Exception as e:
            logger.error(f"Read failed {path}: {e}")
            return ToolResult(success=False, error=str(e))

    async def write(self, path: str, content: str) -> ToolResult:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            async with aiofiles.open(path, "w", encoding="utf-8") as f:
                await f.write(content)
            logger.info(f"Written: {path}")
            return ToolResult(success=True, output=f"Written: {path}")
        except Exception as e:
            logger.error(f"Write failed {path}: {e}")
            return ToolResult(success=False, error=str(e))

    async def edit(self, path: str, old_str: str, new_str: str) -> ToolResult:
        """Claude-style exact string replace"""
        try:
            async with aiofiles.open(path, "r", encoding="utf-8") as f:
                content = await f.read()
            if old_str not in content:
                return ToolResult(success=False, error=f"String not found in {path}")
            new_content = content.replace(old_str, new_str, 1)
            async with aiofiles.open(path, "w", encoding="utf-8") as f:
                await f.write(new_content)
            logger.info(f"Edited: {path}")
            return ToolResult(success=True, output=f"Edited: {path}")
        except Exception as e:
            logger.error(f"Edit failed {path}: {e}")
            return ToolResult(success=False, error=str(e))

    async def delete(self, path: str) -> ToolResult:
        try:
            p = Path(path)
            if p.is_dir():
                shutil.rmtree(path)
            else:
                p.unlink()
            logger.info(f"Deleted: {path}")
            return ToolResult(success=True, output=f"Deleted: {path}")
        except FileNotFoundError:
            return ToolResult(success=False, error=f"Not found: {path}")
        except Exception as e:
            logger.error(f"Delete failed {path}: {e}")
            return ToolResult(success=False, error=str(e))

    async def move(self, src: str, dst: str) -> ToolResult:
        try:
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(src, dst)
            logger.info(f"Moved: {src} → {dst}")
            return ToolResult(success=True, output=f"Moved: {src} → {dst}")
        except Exception as e:
            logger.error(f"Move failed: {e}")
            return ToolResult(success=False, error=str(e))

    async def copy(self, src: str, dst: str) -> ToolResult:
        try:
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            if Path(src).is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            logger.info(f"Copied: {src} → {dst}")
            return ToolResult(success=True, output=f"Copied: {src} → {dst}")
        except Exception as e:
            logger.error(f"Copy failed: {e}")
            return ToolResult(success=False, error=str(e))

    async def list_dir(self, path: str, recursive: bool = False) -> ToolResult:
        try:
            p = Path(path)
            if recursive:
                items = [str(f) for f in p.rglob("*")]
            else:
                items = [str(f) for f in p.iterdir()]
            return ToolResult(success=True, output=items)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def search(self, query: str, directory: str = ".", file_type: Optional[str] = None) -> ToolResult:
        try:
            results = []
            pattern = f"*.{file_type}" if file_type else "*"
            for f in Path(directory).rglob(pattern):
                if f.is_file() and query.lower() in f.name.lower():
                    results.append(str(f))
            return ToolResult(success=True, output=results)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_info(self, path: str) -> ToolResult:
        try:
            p = Path(path)
            stat = p.stat()
            return ToolResult(success=True, output={
                "path": str(p.absolute()),
                "exists": p.exists(),
                "is_file": p.is_file(),
                "is_dir": p.is_dir(),
                "size_bytes": stat.st_size,
                "modified": stat.st_mtime
            })
        except FileNotFoundError:
            return ToolResult(success=False, error=f"Not found: {path}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def zip(self, files: list, output: str) -> ToolResult:
        try:
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in files:
                    p = Path(f)
                    if p.is_dir():
                        for item in p.rglob("*"):
                            if item.is_file():
                                zf.write(item, item.relative_to(p.parent))
                    else:
                        zf.write(f, Path(f).name)
            logger.info(f"Zipped to: {output}")
            return ToolResult(success=True, output=f"Zipped to: {output}")
        except Exception as e:
            logger.error(f"Zip failed: {e}")
            return ToolResult(success=False, error=str(e))

    async def unzip(self, path: str, dest: str) -> ToolResult:
        try:
            with zipfile.ZipFile(path, "r") as zf:
                zf.extractall(dest)
            logger.info(f"Extracted to: {dest}")
            return ToolResult(success=True, output=f"Extracted to: {dest}")
        except Exception as e:
            logger.error(f"Unzip failed: {e}")
            return ToolResult(success=False, error=str(e))
