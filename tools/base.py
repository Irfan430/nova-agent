"""
NOVA Tool Base Class
প্রতিটা tool এটা inherit করে
"""
from dataclasses import dataclass, field
from typing import Any, Optional
from datetime import datetime


@dataclass
class ToolResult:
    success: bool
    output: Any = None
    error: Optional[str] = None
    screenshot_before: Optional[str] = None  # base64
    screenshot_after: Optional[str] = None   # base64
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    tool_name: str = ""
    function_name: str = ""
    params: dict = field(default_factory=dict)


class BaseTool:
    name: str = "base_tool"

    async def execute(self, function_name: str, **params) -> ToolResult:
        """সব tool এই method call করে"""
        fn = getattr(self, function_name, None)
        if not fn:
            return ToolResult(
                success=False,
                error=f"Function '{function_name}' not found in {self.name}",
                tool_name=self.name,
                function_name=function_name,
                params=params
            )
        try:
            result = await fn(**params)
            if isinstance(result, ToolResult):
                result.tool_name = self.name
                result.function_name = function_name
                result.params = params
                return result
            return ToolResult(
                success=True,
                output=result,
                tool_name=self.name,
                function_name=function_name,
                params=params
            )
        except Exception as e:
            return ToolResult(
                success=False,
                error=str(e),
                tool_name=self.name,
                function_name=function_name,
                params=params
            )
