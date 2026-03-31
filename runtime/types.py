from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Optional
import uuid


def _now() -> str:
    return datetime.now().isoformat()


@dataclass
class RuntimeSettings:
    voice_input_enabled: bool = True
    voice_output_enabled: bool = True
    wake_word_enabled: bool = True
    vision_enabled: bool = True
    browser_headless: bool = False
    preferred_browser: str = "chromium"
    browser_runtime_mode: str = "hybrid"
    always_on_top: bool = True
    telegram_enabled: bool = False
    autonomy_mode: str = "full_auto"
    risk_policy: str = "guarded"
    session_cost_limit_usd: float = 2.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ChatMessage:
    role: str
    content: str
    task_id: Optional[str] = None
    status: str = "done"
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ToolEvent:
    task_id: str
    tool: str
    function: str
    params: dict[str, Any] = field(default_factory=dict)
    success: Optional[bool] = None
    duration_ms: float = 0.0
    error: Optional[str] = None
    output_preview: str = ""
    timestamp: str = field(default_factory=_now)
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TaskRun:
    goal: str
    mode: str
    task_policy: str = ""
    answer_source: str = ""
    headless_used: bool = False
    web_verification_used: bool = False
    state: str = "queued"
    summary: str = ""
    requested_browser: str = ""
    effective_browser: str = ""
    browser_mode: str = ""
    browser_progress: str = ""
    browser_preflight: str = ""
    browser_reused: bool = False
    active_browser_source: str = ""
    browser_engine_in_use: str = ""
    browser_session_ready: bool = False
    browser_use_ready: bool = False
    browser_last_obstruction: str = ""
    browser_retry_reason: str = ""
    visible_action: str = ""
    results_collected: int = 0
    cost: dict[str, Any] = field(default_factory=dict)
    task_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
