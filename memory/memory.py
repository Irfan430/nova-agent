"""
NOVA Memory System
Short-term: session context
Long-term: JSON file pattern store (no ChromaDB required) + optional ChromaDB
Session Journal: cross-session persistence (JSONL)
Pattern Memory: successful task patterns for learning
"""
import json
import os
from datetime import datetime
from difflib import SequenceMatcher
from typing import List, Optional
from pathlib import Path
from loguru import logger


class ShortTermMemory:
    """Session-এর last N actions মনে রাখে"""

    def __init__(self, max_size: int = 20):
        self.max_size = max_size
        self._history = []

    def add(self, action: dict):
        self._history.append({**action, "timestamp": datetime.now().isoformat()})
        if len(self._history) > self.max_size:
            self._history.pop(0)

    def get_recent(self, n: int = 5) -> List[dict]:
        return self._history[-n:]

    def get_all(self) -> List[dict]:
        return self._history.copy()

    def clear(self):
        self._history = []

    def load_from_journal(self, journal_entries: List[dict], n: int = 5):
        """Session start-এ journal থেকে warm context load করো"""
        for entry in journal_entries[-n:]:
            self._history.append({
                "tool": "session_journal",
                "function": "recall",
                "goal": entry.get("goal", ""),
                "success": entry.get("success", False),
                "timestamp": entry.get("timestamp", "")
            })

    def to_context_string(self, n: int = 5) -> str:
        recent = self.get_recent(n)
        if not recent:
            return "কোনো আগের action নেই।"
        lines = []
        for i, a in enumerate(recent, 1):
            tool = a.get("tool", "?")
            fn = a.get("function", "?")
            success = "✓" if a.get("success") else "✗"
            if tool == "session_journal":
                goal = a.get("goal", "")[:50]
                lines.append(f"{i}. {success} [prev session] {goal}")
            else:
                duration = a.get("duration_ms", "")
                dur_str = f" ({duration:.0f}ms)" if duration else ""
                lines.append(f"{i}. {success} {tool}.{fn}(){dur_str}")
        return "\n".join(lines)


class SessionJournal:
    """Cross-session persistence — JSONL file-এ task history রাখে"""

    def __init__(self, journal_path: str = "./data/memory/journal.jsonl"):
        self.journal_path = Path(journal_path)
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        goal: str,
        result: dict,
        cost_usd: float = 0.0,
        success: bool = True,
        summary: str = "",
        mode: str = "agent",
        task_id: str = "",
        metadata: Optional[dict] = None,
    ):
        """Task complete হলে journal-এ লিখো"""
        try:
            entry = {
                "timestamp": datetime.now().isoformat(),
                "task_id": task_id,
                "goal": goal,
                "mode": mode,
                "success": success,
                "steps_completed": result.get("steps_completed", 0),
                "cost_usd": round(cost_usd, 6),
                "summary": summary,
                "result": result,
                "metadata": metadata or {},
            }
            with open(self.journal_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            logger.debug(f"Journal: recorded task '{goal[:40]}'")
        except Exception as e:
            logger.warning(f"Journal write failed: {e}")

    def get_recent(self, n: int = 10) -> List[dict]:
        """Last N tasks পড়ো"""
        if not self.journal_path.exists():
            return []
        try:
            lines = self.journal_path.read_text(encoding="utf-8").strip().splitlines()
            entries = []
            for line in lines:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
            return entries[-n:]
        except Exception as e:
            logger.warning(f"Journal read failed: {e}")
            return []

    def get_stats(self) -> dict:
        """Total tasks, cost, success rate"""
        entries = self.get_recent(n=10000)
        if not entries:
            return {"total": 0, "successful": 0, "total_cost": 0.0, "success_rate": 0.0}
        successful = sum(1 for e in entries if e.get("success"))
        total_cost = sum(e.get("cost_usd", 0) for e in entries)
        return {
            "total": len(entries),
            "successful": successful,
            "total_cost": round(total_cost, 4),
            "success_rate": round(successful / len(entries) * 100, 1) if entries else 0
        }

    def search(self, query: str, n: int = 5) -> List[dict]:
        """Query দিয়ে journal search করো"""
        entries = self.get_recent(n=1000)
        query_lower = query.lower()
        matches = [e for e in entries if query_lower in e.get("goal", "").lower()]
        return matches[-n:]


class LongTermMemory:
    """JSON-based pattern store — ChromaDB optional
    Successful task patterns save করে, similar patterns find করে"""

    def __init__(self, persist_dir: str = "./data/memory"):
        self.persist_dir = Path(persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.patterns_file = self.persist_dir / "patterns.json"
        self._patterns: List[dict] = []
        self._load_patterns()

    def _load_patterns(self):
        """JSON file থেকে patterns load করো"""
        if self.patterns_file.exists():
            try:
                self._patterns = json.loads(self.patterns_file.read_text(encoding="utf-8"))
                logger.debug(f"Loaded {len(self._patterns)} patterns from JSON")
            except (json.JSONDecodeError, Exception) as e:
                logger.warning(f"Pattern file corrupted, starting fresh: {e}")
                self._patterns = []
        else:
            self._patterns = []

    def _save_patterns(self):
        """Patterns JSON file-এ save করো"""
        try:
            # Keep max 500 patterns (FIFO)
            if len(self._patterns) > 500:
                self._patterns = self._patterns[-500:]
            self.patterns_file.write_text(
                json.dumps(self._patterns, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
        except Exception as e:
            logger.error(f"Pattern save failed: {e}")

    def _similarity(self, a: str, b: str) -> float:
        """Simple string similarity (0-1)"""
        return SequenceMatcher(None, a.lower(), b.lower()).ratio()

    async def save_pattern(self, goal: str, steps: List[dict], success: bool):
        """Task pattern save করো"""
        try:
            # Sanitize steps — only keep serializable fields
            clean_steps = []
            for s in steps:
                clean = {}
                for k, v in s.items():
                    try:
                        json.dumps(v)
                        clean[k] = v
                    except (TypeError, ValueError):
                        clean[k] = str(v)[:200]
                clean_steps.append(clean)

            pattern = {
                "goal": goal,
                "steps": clean_steps,
                "success": success,
                "timestamp": datetime.now().isoformat(),
                "tools_used": list(set(
                    s.get("action", {}).get("tool", s.get("tool_hint", ""))
                    for s in steps if isinstance(s, dict)
                ))
            }
            self._patterns.append(pattern)
            self._save_patterns()
            logger.debug(f"Pattern saved: {goal[:50]}")
        except Exception as e:
            logger.error(f"Pattern save failed: {e}")

    async def find_similar(self, goal: str, n: int = 3, threshold: float = 0.3) -> List[dict]:
        """Similar past patterns খোঁজো — simple string matching"""
        if not self._patterns:
            return []
        try:
            scored = []
            for p in self._patterns:
                sim = self._similarity(goal, p.get("goal", ""))
                # Boost score for successful patterns
                if p.get("success"):
                    sim *= 1.2
                if sim >= threshold:
                    scored.append((sim, p))

            scored.sort(key=lambda x: x[0], reverse=True)
            results = [p for _, p in scored[:n]]
            logger.debug(f"Found {len(results)} similar patterns (threshold={threshold})")
            return results
        except Exception as e:
            logger.warning(f"Pattern search failed: {e}")
            return []

    def get_user_preferences(self) -> dict:
        """User-এর frequently used tools এবং common goals track করো"""
        if not self._patterns:
            return {"frequent_tools": {}, "common_goals": []}
        tool_counts = {}
        goals = []
        for p in self._patterns[-50:]:  # last 50 patterns
            goals.append(p.get("goal", ""))
            for t in p.get("tools_used", []):
                if t:
                    tool_counts[t] = tool_counts.get(t, 0) + 1

        # Sort tools by frequency
        sorted_tools = dict(sorted(tool_counts.items(), key=lambda x: x[1], reverse=True))
        return {
            "frequent_tools": sorted_tools,
            "common_goals": goals[-10:],
            "total_patterns": len(self._patterns),
            "success_rate": round(
                sum(1 for p in self._patterns if p.get("success")) / max(len(self._patterns), 1) * 100, 1
            )
        }


class SessionState:
    """
    Single session-এর মধ্যে current context মনে রাখে।
    Agent restart = session reset।
    Browser URL, active app, last goal result ট্র্যাক করে।
    """

    def __init__(self):
        self.current_url: str = ""
        self.current_page_title: str = ""
        self.active_app: str = ""
        self.last_goal: str = ""
        self.last_goal_success: bool = False
        self.last_goal_summary: str = ""
        self._goal_history: list = []   # [(goal, success, summary), ...]

    def update_browser(self, url: str = "", title: str = ""):
        if url:
            self.current_url = url
        if title:
            self.current_page_title = title

    def update_app(self, app: str):
        if app:
            self.active_app = app

    def record_goal(self, goal: str, success: bool, summary: str = ""):
        self.last_goal = goal
        self.last_goal_success = success
        self.last_goal_summary = summary
        self._goal_history.append({
            "goal": goal,
            "success": success,
            "summary": summary[:120],
            "timestamp": datetime.now().isoformat(),
        })
        # শুধু শেষ 10টা রাখো
        self._goal_history = self._goal_history[-10:]

    def to_context_string(self) -> str:
        """Decompose/decide prompt-এ inject করার জন্য"""
        lines = []

        if self.current_url:
            lines.append(f"বর্তমান ব্রাউজার URL: {self.current_url}")
        if self.current_page_title:
            lines.append(f"বর্তমান পেজ: {self.current_page_title}")
        if self.active_app and not self.current_url:
            lines.append(f"সক্রিয় অ্যাপ: {self.active_app}")

        if self._goal_history:
            lines.append("এই session-এ আগের কাজ:")
            for entry in self._goal_history[-5:]:
                status = "✓" if entry["success"] else "✗"
                lines.append(f"  {status} {entry['goal'][:60]}")
                if entry["summary"]:
                    lines.append(f"     → {entry['summary'][:80]}")

        return "\n".join(lines) if lines else ""

    def is_browser_open(self) -> bool:
        return bool(self.current_url)

    def is_on_site(self, domain: str) -> bool:
        """যেমন: is_on_site('youtube.com')"""
        return domain.lower() in self.current_url.lower()

    def reset(self):
        self.__init__()


class CheckpointManager:
    """Task crash হলে resume করার জন্য"""

    def __init__(self, checkpoint_dir: str = "./data/checkpoints"):
        self.checkpoint_dir = Path(checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def save(self, task_id: str, goal: str, steps: List[dict], current_step: int):
        try:
            # Sanitize steps for JSON
            clean_steps = []
            for s in steps:
                clean = {}
                for k, v in s.items():
                    try:
                        json.dumps(v)
                        clean[k] = v
                    except (TypeError, ValueError):
                        clean[k] = str(v)[:200]
                clean_steps.append(clean)

            data = {
                "task_id": task_id,
                "goal": goal,
                "steps": clean_steps,
                "current_step": current_step,
                "saved_at": datetime.now().isoformat()
            }
            path = self.checkpoint_dir / f"{task_id}.json"
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        except Exception as e:
            logger.error(f"Checkpoint save failed: {e}")

    def load(self, task_id: str) -> Optional[dict]:
        path = self.checkpoint_dir / f"{task_id}.json"
        if path.exists():
            try:
                return json.loads(path.read_text())
            except Exception as e:
                logger.error(f"Checkpoint load failed: {e}")
        return None

    def delete(self, task_id: str):
        path = self.checkpoint_dir / f"{task_id}.json"
        if path.exists():
            try:
                path.unlink()
            except Exception as e:
                logger.error(f"Checkpoint delete failed: {e}")

    def list_pending(self) -> List[dict]:
        checkpoints = []
        for f in self.checkpoint_dir.glob("*.json"):
            try:
                checkpoints.append(json.loads(f.read_text()))
            except Exception as e:
                logger.warning(f"Could not read checkpoint {f}: {e}")
        return checkpoints
