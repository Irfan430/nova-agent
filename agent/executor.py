from __future__ import annotations

from typing import Any


class Executor:
    """Central execution engine that runs plans through the legacy NOVALoop."""

    def __init__(self, loop_engine, memory_manager, task_manager):
        self.loop_engine = loop_engine
        self.memory_manager = memory_manager
        self.task_manager = task_manager

    async def run_plan(self, *, task_id: str, goal: str, mode: str, plan: dict[str, Any],
                       conversation_context: str) -> dict[str, Any]:
        await self.task_manager.enqueue(task_id, goal, mode)
        await self.task_manager.wait_turn(task_id)
        self.memory_manager.inject_working_context(
            task_id,
            active_goal=goal,
            plan_steps=plan.get("step_count", len(plan.get("steps", []))),
            mode=mode,
        )
        try:
            return await self.loop_engine.run(
                goal,
                mode=mode,
                task_id=task_id,
                conversation_context=conversation_context,
                preplanned_steps=plan.get("steps"),
            )
        finally:
            self.memory_manager.clear_working_context(task_id)

    async def run_direct_command(self, *, task_id: str, command: str, mode: str) -> dict[str, Any]:
        await self.task_manager.enqueue(task_id, command, mode)
        await self.task_manager.wait_turn(task_id)
        self.memory_manager.inject_working_context(task_id, active_goal=command, mode=mode)
        try:
            return await self.loop_engine.run_direct_command(command, task_id=task_id, mode=mode)
        finally:
            self.memory_manager.clear_working_context(task_id)

    def request_stop(self) -> None:
        self.loop_engine.request_stop()
