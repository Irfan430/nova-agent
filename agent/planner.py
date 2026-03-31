from __future__ import annotations

from typing import Any

from core.reasoner import Reasoner


class Planner:
    """LLM-backed planner with plan generation, replan, and reflection."""

    def __init__(self, reasoner: Reasoner, tool_registry):
        self.reasoner = reasoner
        self.tool_registry = tool_registry

    async def create_plan(self, goal: str, *, execution_mode: str, conversation_context: str,
                          similar_patterns: list[dict[str, Any]]) -> dict[str, Any]:
        steps = await self.reasoner.decompose_goal(
            goal,
            similar_patterns=similar_patterns,
            execution_mode=execution_mode,
            conversation_context=conversation_context,
            tool_catalog=self.tool_registry.describe_for_prompt(),
        )
        return {
            "goal": goal,
            "mode": execution_mode,
            "steps": steps,
            "step_count": len(steps),
        }

    async def reflect(self, goal: str, plan: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        success = bool(result.get("success"))
        completed = result.get("steps_completed", 0)
        total = plan.get("step_count", len(plan.get("steps", [])))
        next_step = ""
        if not success:
            next_step = "Review the last failed step and re-run with a different tool or selector."
        return {
            "success": success,
            "completed_steps": completed,
            "total_steps": total,
            "next_step": next_step,
            "notes": result.get("summary", ""),
        }
