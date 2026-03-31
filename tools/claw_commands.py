"""
NOVA Claw Commands Tool
Integrates commands from claw-code-main.zip
"""
import json
from pathlib import Path
from typing import Optional, List, Dict, Any
from tools.base import BaseTool, ToolResult

class ClawCommandsTool(BaseTool):
    name = "claw_commands_tool"

    def __init__(self):
        self.snapshot_path = Path(__file__).resolve().parent.parent / "data" / "claw_commands_snapshot.json"
        self._commands = self._load_commands()

    def _load_commands(self) -> List[Dict[str, str]]:
        if not self.snapshot_path.exists():
            return []
        try:
            with open(self.snapshot_path, "r") as f:
                return json.load(f)
        except Exception:
            return []

    async def list_commands(self, query: Optional[str] = None) -> ToolResult:
        """List all integrated claw commands, optionally filtered by query."""
        commands = self._commands
        if query:
            query = query.lower()
            commands = [c for c in commands if query in c["name"].lower() or query in c.get("responsibility", "").lower()]
        
        return ToolResult(success=True, output=commands)

    async def get_command_info(self, name: str) -> ToolResult:
        """Get detailed info about a specific claw command."""
        for cmd in self._commands:
            if cmd["name"] == name:
                return ToolResult(success=True, output=cmd)
        return ToolResult(success=False, error=f"Command '{name}' not found.")

    async def execute_claw_command(self, name: str, params: Optional[Dict[str, Any]] = None) -> ToolResult:
        """
        Execute a claw command. 
        Note: These are mirrored commands, execution logic is handled by NOVA's core tools.
        """
        cmd_info = await self.get_command_info(name)
        if not cmd_info.success:
            return cmd_info
        
        # In a real scenario, this would map to specific bash/file/browser operations.
        # For now, we acknowledge the command and its responsibility.
        return ToolResult(
            success=True, 
            output=f"Executing Claw command: {name}. Responsibility: {cmd_info.output.get('responsibility')}"
        )
