from __future__ import annotations

from typing import Any

from memory.memory import CheckpointManager, LongTermMemory, SessionJournal, ShortTermMemory


class MemoryManager:
    """Unified facade for short-term, long-term, working, and journal memory."""

    def __init__(self):
        self.short_term = ShortTermMemory()
        self.long_term = LongTermMemory()
        self.checkpoints = CheckpointManager()
        self.journal = SessionJournal()
        self.working_memory: dict[str, dict[str, Any]] = {}

        recent = self.journal.get_recent(n=5)
        if recent:
            self.short_term.load_from_journal(recent)

    async def find_similar_patterns(self, goal: str, n: int = 3) -> list[dict[str, Any]]:
        return await self.long_term.find_similar(goal, n=n)

    def inject_working_context(self, task_id: str, **values: Any) -> None:
        bucket = self.working_memory.setdefault(task_id, {})
        bucket.update(values)

    def get_working_context(self, task_id: str) -> dict[str, Any]:
        return dict(self.working_memory.get(task_id, {}))

    def clear_working_context(self, task_id: str) -> None:
        self.working_memory.pop(task_id, None)

    def build_context(self, task_id: str, conversation_context: str = "", history_items: int = 8) -> str:
        parts = []
        if conversation_context:
            parts.append("[conversation]")
            parts.append(conversation_context)

        history = self.short_term.to_context_string(history_items)
        if history:
            parts.append("[recent actions]")
            parts.append(history)

        working = self.get_working_context(task_id)
        if working:
            parts.append("[working memory]")
            for key, value in working.items():
                parts.append(f"{key}: {value}")

        prefs = self.long_term.get_user_preferences()
        if prefs.get("frequent_tools"):
            parts.append("[user preferences]")
            parts.append(str(prefs))

        return "\n".join(parts).strip()

    def remember_tool_use(self, *, tool: str, function: str, params: dict[str, Any], success: bool,
                          error: str | None = None, duration_ms: float = 0.0) -> None:
        self.short_term.add(
            {
                "tool": tool,
                "function": function,
                "params": params,
                "success": success,
                "error": error,
                "duration_ms": duration_ms,
            }
        )

    async def save_pattern(self, goal: str, steps: list[dict[str, Any]], success: bool) -> None:
        await self.long_term.save_pattern(goal, steps, success)
