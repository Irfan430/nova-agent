"""
NOVA Session Logger
প্রতিটা action JSONL file-এ log করে
"""
import json
import os
from datetime import datetime
from pathlib import Path
from loguru import logger


class SessionLogger:
    """প্রতিটি tool execution JSONL-এ log করে"""

    def __init__(self, log_dir: str = "./logs"):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_file = self.log_dir / f"session_{ts}.jsonl"
        self.session_id = ts
        logger.debug(f"Session log: {self.log_file}")

    def log_action(self, tool: str, function: str, params: dict,
                   success: bool, error: str = None, duration_ms: float = 0,
                   cost_usd: float = 0.0):
        """একটি action log করো"""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "session": self.session_id,
            "tool": tool,
            "function": function,
            "params": _safe_params(params),
            "success": success,
            "error": error,
            "duration_ms": round(duration_ms, 1),
            "cost_usd": round(cost_usd, 6)
        }
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.warning(f"Session log write failed: {e}")

    def log_event(self, event_type: str, data: dict = None):
        """Custom event log করো (e.g. goal_start, goal_end, replan)"""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "session": self.session_id,
            "event": event_type,
            "data": data or {}
        }
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.warning(f"Session event log failed: {e}")

    def get_log_path(self) -> str:
        return str(self.log_file)


def _safe_params(params: dict) -> dict:
    """Large params (screenshots, file content) truncate করো"""
    safe = {}
    for k, v in params.items():
        if isinstance(v, str) and len(v) > 500:
            safe[k] = v[:200] + f"... ({len(v)} chars)"
        else:
            safe[k] = v
    return safe
