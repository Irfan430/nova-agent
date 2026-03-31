from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class ManagedTask:
    task_id: str
    goal: str
    mode: str
    state: str = "queued"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    started_at: str | None = None
    finished_at: str | None = None
    current_step: int = 0
    total_steps: int = 0
    summary: str = ""
    reflection: dict[str, Any] = field(default_factory=dict)


class TaskManager:
    """Tracks queue state and task lifecycle for autonomous runs."""

    def __init__(self):
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: dict[str, ManagedTask] = {}

    async def enqueue(self, task_id: str, goal: str, mode: str) -> ManagedTask:
        managed = ManagedTask(task_id=task_id, goal=goal, mode=mode)
        self._tasks[task_id] = managed
        await self._queue.put(task_id)
        return managed

    async def wait_turn(self, task_id: str) -> ManagedTask:
        queued_task_id = await self._queue.get()
        if queued_task_id != task_id:
            # Preserve order even if callers misuse the API.
            await self._queue.put(queued_task_id)
            queued_task_id = await self._queue.get()
        managed = self._tasks[queued_task_id]
        managed.state = "running"
        managed.started_at = datetime.now().isoformat()
        return managed

    def update_progress(self, task_id: str, current_step: int, total_steps: int) -> None:
        managed = self._tasks.get(task_id)
        if managed:
            managed.current_step = current_step
            managed.total_steps = total_steps

    def finish(self, task_id: str, summary: str, reflection: dict[str, Any], success: bool) -> ManagedTask | None:
        managed = self._tasks.get(task_id)
        if not managed:
            return None
        managed.state = "done" if success else "failed"
        managed.finished_at = datetime.now().isoformat()
        managed.summary = summary
        managed.reflection = reflection
        return managed

    def cancel(self, task_id: str) -> ManagedTask | None:
        managed = self._tasks.get(task_id)
        if not managed:
            return None
        managed.state = "cancelled"
        managed.finished_at = datetime.now().isoformat()
        managed.summary = "Task cancelled by user."
        return managed

    def snapshot(self) -> list[dict[str, Any]]:
        return [task.__dict__.copy() for task in self._tasks.values()]
