from __future__ import annotations

import inspect
from typing import Any


class ToolRegistry:
    """Central registry for all runtime tools and their schemas."""

    def __init__(self, tools: dict[str, Any] | None = None):
        self._tools: dict[str, Any] = {}
        if tools:
            for name, tool in tools.items():
                self.register(name, tool)

    def register(self, name: str, tool: Any) -> None:
        self._tools[name] = tool

    def get(self, name: str) -> Any | None:
        return self._tools.get(name)

    def all(self) -> dict[str, Any]:
        return dict(self._tools)

    def names(self) -> list[str]:
        return sorted(self._tools.keys())

    def describe(self) -> list[dict[str, Any]]:
        catalog = []
        for name, tool in sorted(self._tools.items()):
            catalog.append(
                {
                    "name": name,
                    "description": getattr(tool, "__doc__", "") or f"{name} runtime tool",
                    "input_schema": self._build_input_schema(tool),
                }
            )
        return catalog

    def describe_for_prompt(self) -> str:
        lines = []
        for item in self.describe():
            fields = ", ".join(
                f"{key}: {value}"
                for key, value in sorted(item["input_schema"].items())
            ) or "no explicit params"
            lines.append(f"- {item['name']}: {item['description'].strip()} | params: {fields}")
        return "\n".join(lines) or "No tools registered."

    def _build_input_schema(self, tool: Any) -> dict[str, str]:
        schema: dict[str, str] = {}
        for attr_name in dir(tool):
            if attr_name.startswith("_") or attr_name == "execute":
                continue
            fn = getattr(tool, attr_name)
            if not callable(fn):
                continue
            try:
                sig = inspect.signature(fn)
            except (TypeError, ValueError):
                continue
            params = [
                name
                for name, parameter in sig.parameters.items()
                if name != "self" and parameter.kind in (parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY)
            ]
            schema[attr_name] = ", ".join(params) or "none"
        return schema
