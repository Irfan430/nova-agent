from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from datetime import datetime
from typing import Any, Optional
import re

from loguru import logger

from agent.core import NovaAgent
from runtime.orchestrator import OrchestrationDecision, TaskOrchestrator
from runtime.settings import SettingsManager
from runtime.telegram import TelegramBridge
from runtime.types import ChatMessage, RuntimeSettings, TaskRun, ToolEvent


class RuntimeState:
    def __init__(self, settings: RuntimeSettings):
        self._lock = threading.RLock()
        self.settings = settings
        self.messages: list[ChatMessage] = []
        self.tasks: list[TaskRun] = []
        self.tool_events: list[ToolEvent] = []
        self.current_task_id: Optional[str] = None
        self.status = "Ready"
        self.current_step = ""
        self.current_thinking = ""
        self.cost_status = "$0.0000"
        self.last_error = ""
        self.last_result: dict[str, Any] = {}
        self.default_browser = settings.preferred_browser
        self.requested_browser = ""
        self.active_browser = settings.preferred_browser
        self.browser_mode = ""
        self.browser_progress = ""
        self.browser_preflight = ""
        self.browser_reused = False
        self.active_browser_source = ""
        self.browser_engine_in_use = "native"
        self.browser_session_ready = False
        self.browser_use_ready = False
        self.browser_last_obstruction = ""
        self.browser_retry_reason = ""
        self.visible_action = ""
        self.results_collected = 0
        self.health: dict[str, Any] = {}
        self.task_policy = ""
        self.answer_source = ""
        self.headless_used = False
        self.web_verification_used = False
        self.last_results: dict[str, Any] = {}
        self.awaiting_selection: bool = False
        self.last_query: str = ""

    def add_message(self, message: ChatMessage) -> None:
        with self._lock:
            self.messages.append(message)
            self.messages = self.messages[-200:]

    def add_task(self, task: TaskRun) -> None:
        with self._lock:
            self.tasks.append(task)
            self.current_task_id = task.task_id

    def update_task(self, task_id: str, **changes: Any) -> None:
        with self._lock:
            for task in self.tasks:
                if task.task_id == task_id:
                    for key, value in changes.items():
                        setattr(task, key, value)
                    if task.state in {"done", "failed", "cancelled"}:
                        self.current_task_id = None
                    return

    def set_status(self, status: str) -> None:
        with self._lock:
            self.status = status

    def set_step(self, text: str) -> None:
        with self._lock:
            self.current_step = text

    def set_thinking(self, text: str) -> None:
        with self._lock:
            self.current_thinking = text

    def set_cost(self, cost: str) -> None:
        with self._lock:
            self.cost_status = cost

    def set_error(self, error: str) -> None:
        with self._lock:
            self.last_error = error

    def set_result(self, result: dict[str, Any]) -> None:
        with self._lock:
            self.last_result = result

    def set_browser_runtime(self, *, mode: str | None = None, progress: str | None = None,
                            visible_action: str | None = None, results_collected: int | None = None,
                            default_browser: str | None = None, requested_browser: str | None = None,
                            active_browser: str | None = None, browser_preflight: str | None = None,
                            browser_reused: bool | None = None, active_browser_source: str | None = None,
                            browser_engine_in_use: str | None = None, browser_session_ready: bool | None = None,
                            browser_use_ready: bool | None = None, browser_last_obstruction: str | None = None,
                            browser_retry_reason: str | None = None) -> None:
        with self._lock:
            if mode is not None:
                self.browser_mode = mode
            if progress is not None:
                self.browser_progress = progress
            if default_browser is not None:
                self.default_browser = default_browser
            if requested_browser is not None:
                self.requested_browser = requested_browser
            if active_browser is not None:
                self.active_browser = active_browser
            if browser_preflight is not None:
                self.browser_preflight = browser_preflight
            if browser_reused is not None:
                self.browser_reused = browser_reused
            if active_browser_source is not None:
                self.active_browser_source = active_browser_source
            if browser_engine_in_use is not None:
                self.browser_engine_in_use = browser_engine_in_use
            if browser_session_ready is not None:
                self.browser_session_ready = browser_session_ready
            if browser_use_ready is not None:
                self.browser_use_ready = browser_use_ready
            if browser_last_obstruction is not None:
                self.browser_last_obstruction = browser_last_obstruction
            if browser_retry_reason is not None:
                self.browser_retry_reason = browser_retry_reason
            if visible_action is not None:
                self.visible_action = visible_action
            if results_collected is not None:
                self.results_collected = results_collected

    def set_health(self, health: dict[str, Any]) -> None:
        with self._lock:
            self.health = health

    def set_selection_state(self, *, last_results: dict[str, Any] | None = None,
                            awaiting_selection: bool | None = None,
                            last_query: str | None = None) -> None:
        with self._lock:
            if last_results is not None:
                self.last_results = last_results
            if awaiting_selection is not None:
                self.awaiting_selection = awaiting_selection
            if last_query is not None:
                self.last_query = last_query

    def add_tool_event(self, event: ToolEvent) -> None:
        with self._lock:
            self.tool_events.append(event)
            self.tool_events = self.tool_events[-200:]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "settings": self.settings.to_dict(),
                "messages": [m.to_dict() for m in self.messages],
                "tasks": [t.to_dict() for t in self.tasks],
                "tool_events": [e.to_dict() for e in self.tool_events],
                "current_task_id": self.current_task_id,
                "status": self.status,
                "current_step": self.current_step,
                "current_thinking": self.current_thinking,
                "cost_status": self.cost_status,
                "last_error": self.last_error,
                "last_result": self.last_result,
                "default_browser": self.default_browser,
                "requested_browser": self.requested_browser,
                "active_browser": self.active_browser,
                "browser_mode": self.browser_mode,
                "browser_progress": self.browser_progress,
                "browser_preflight": self.browser_preflight,
                "browser_reused": self.browser_reused,
                "active_browser_source": self.active_browser_source,
                "browser_engine_in_use": self.browser_engine_in_use,
                "browser_session_ready": self.browser_session_ready,
                "browser_use_ready": self.browser_use_ready,
                "browser_last_obstruction": self.browser_last_obstruction,
                "browser_retry_reason": self.browser_retry_reason,
                "visible_action": self.visible_action,
                "results_collected": self.results_collected,
                "task_policy": self.task_policy,
                "answer_source": self.answer_source,
                "headless_used": self.headless_used,
                "web_verification_used": self.web_verification_used,
                "last_results": self.last_results,
                "awaiting_selection": self.awaiting_selection,
                "last_query": self.last_query,
                "health": self.health,
            }


class _AsyncRuntime:
    def __init__(self, settings_manager: SettingsManager, state: RuntimeState,
                 enable_voice_listener: bool = True):
        self.settings_manager = settings_manager
        self.state = state
        self.enable_voice_listener = enable_voice_listener
        self.orchestrator = TaskOrchestrator()
        self.agent = None
        self.tts = None
        self.stt = None
        self.telegram: Optional[TelegramBridge] = None
        self._wake_task: Optional[asyncio.Task] = None
        self._current_task: Optional[asyncio.Task] = None
        self._run_lock = asyncio.Lock()
        self._telegram_task: Optional[asyncio.Task] = None
        self._initialised = False

    async def initialize(self) -> None:
        if self._initialised:
            return
        await self._setup_tts()
        await self._setup_stt()
        await self._setup_telegram()

        settings_provider = self.settings_manager.get_runtime_settings
        self.agent = NovaAgent(
            tts=self.tts,
            overlay=None,
            event_handler=self.handle_loop_event,
            settings_provider=settings_provider,
        )
        health = await self.agent.health_check()
        self.state.set_health(health)
        self._initialised = True

    async def _setup_tts(self) -> None:
        settings = self.settings_manager.get_runtime_settings()
        if not settings.voice_output_enabled:
            self.tts = None
            return
        try:
            from voice.tts import TTS

            self.tts = TTS()
        except Exception as exc:
            logger.warning(f"TTS disabled: {exc}")
            self.tts = None

    async def _setup_stt(self) -> None:
        if not self.enable_voice_listener:
            self.stt = None
            return
        settings = self.settings_manager.get_runtime_settings()
        if not settings.voice_input_enabled or not settings.wake_word_enabled:
            if self.stt:
                self.stt.stop()
            self.stt = None
            return

        if self.stt is None:
            try:
                from voice.stt import STT

                self.stt = STT()
            except Exception as exc:
                logger.warning(f"STT disabled: {exc}")
                self.stt = None
                return

        if self._wake_task and not self._wake_task.done():
            return
        self._wake_task = asyncio.create_task(self._listen_for_wake_word())

    async def _setup_telegram(self) -> None:
        config = self.settings_manager.get_telegram_config()
        if not config.get("enabled"):
            self.telegram = None
            return
        self.telegram = TelegramBridge(
            bot_token=config.get("bot_token", ""),
            allowed_user_id=str(config.get("allowed_user_id", "")),
            on_message=self._handle_telegram_message,
        )
        if not self.telegram.enabled:
            logger.warning("Telegram enabled in config but token/user id missing")
            self.telegram = None
            return
        if self._telegram_task and not self._telegram_task.done():
            return
        self._telegram_task = asyncio.create_task(self.telegram.poll_forever())
        await self.telegram.send_message("NOVA bot is online and ready.")

    async def _handle_telegram_message(self, text: str) -> None:
        self.state.add_message(ChatMessage(role="user", content=f"[Telegram] {text}", status="done"))
        await self.handle_user_message(text)

    async def _listen_for_wake_word(self) -> None:
        if not self.stt:
            return

        async def on_command(text: str) -> None:
            await self.handle_user_message(text)

        try:
            await self.stt.listen_for_wake_word(on_command)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning(f"Wake-word listener stopped: {exc}")

    async def update_setting(self, key: str, value: Any) -> RuntimeSettings:
        settings = self.settings_manager.update_runtime_setting(key, value)
        self.state.settings = settings
        self.state.set_browser_runtime(default_browser=settings.preferred_browser, active_browser=settings.preferred_browser)
        if key in {"voice_output_enabled"}:
            await self._setup_tts()
        if key in {"voice_input_enabled", "wake_word_enabled"}:
            if self._wake_task and not self._wake_task.done():
                self.stt.stop()
                self._wake_task.cancel()
            await self._setup_stt()
        if key == "browser_headless" and self.agent:
            browser_tool = self.agent.tools.get("browser_tool")
            if browser_tool and hasattr(browser_tool, "set_headless_override"):
                browser_tool.set_headless_override(value)
        if key == "preferred_browser" and self.agent:
            browser_tool = self.agent.tools.get("browser_tool")
            if browser_tool and hasattr(browser_tool, "set_browser_preference"):
                browser_tool.set_browser_preference(value)
            smart_browser_tool = self.agent.tools.get("smart_browser_tool")
            if smart_browser_tool and hasattr(smart_browser_tool, "set_browser_preference"):
                smart_browser_tool.set_browser_preference(value)
            if hasattr(self.agent, "browser_runtime"):
                self.agent.browser_runtime.set_default_browser(value)
        return settings

    async def handle_user_message(self, text: str) -> dict[str, Any]:
        await self.initialize()
        cleaned = text.strip()
        if not cleaned:
            return {"success": False, "error": "Empty message"}

        user_message = ChatMessage(role="user", content=cleaned, status="done")
        self.state.add_message(user_message)

        # Inline selection/scroll/crawl handling
        selection_index = self._parse_selection_index(cleaned)
        if selection_index is not None and self.state.awaiting_selection and self.state.last_results:
            return await self._run_selection_task(cleaned, selection_index)

        scroll_direction = self._parse_scroll_direction(cleaned)
        if scroll_direction:
            return await self._run_scroll_task(cleaned, scroll_direction)

        if self._is_crawl_command(cleaned):
            return await self._run_crawl_task(cleaned)

        requested_browser = self.orchestrator.extract_browser_preference(cleaned)
        decision = self.orchestrator.classify(cleaned)
        task = TaskRun(
            goal=decision.goal,
            mode=decision.mode,
            task_policy=decision.task_policy or "",
            browser_mode=decision.browser_mode or "",
            requested_browser=decision.requested_browser or "",
            effective_browser=decision.requested_browser or self.state.settings.preferred_browser,
        )
        self.state.add_task(task)
        self.state.set_status(f"Queued: {decision.goal[:60]}")
        if decision.browser_mode:
            self.state.set_browser_runtime(
                mode=decision.browser_mode,
                progress="queued",
                visible_action="browser task queued",
                results_collected=0,
                default_browser=self.state.settings.preferred_browser,
                requested_browser=decision.requested_browser or "",
                active_browser=decision.requested_browser or self.state.settings.preferred_browser,
                browser_engine_in_use="native" if decision.browser_mode != "browser_semantic_assist" else "browser-use",
                browser_session_ready=False,
                browser_use_ready=False,
            )
        self.state.add_message(
            ChatMessage(
                role="assistant",
                content=f"Planning in {decision.mode} mode.",
                task_id=task.task_id,
                status="streaming",
            )
        )

        result = await self._run_task(task, decision)
        return result

    def _parse_selection_index(self, text: str) -> Optional[int]:
        lowered = text.lower().strip()
        if lowered.isdigit():
            return int(lowered)
        match = re.search(r"(play|open|click|প্লে|খুলো|ক্লিক)\s*(?:result|video|রেজাল্ট|ভিডিও)?\s*(\d+)", lowered)
        if match:
            return int(match.group(2))
        return None

    def _parse_scroll_direction(self, text: str) -> str:
        lowered = text.lower()
        if any(word in lowered for word in ["scroll up", "উপরে", "up"]):
            return "up"
        if any(word in lowered for word in ["scroll down", "নিচে", "down"]):
            return "down"
        if any(word in lowered for word in ["scroll left", "বামে", "left"]):
            return "left"
        if any(word in lowered for word in ["scroll right", "ডানে", "right"]):
            return "right"
        return ""

    def _is_crawl_command(self, text: str) -> bool:
        lowered = text.lower()
        return "crawl" in lowered or "ক্রল" in lowered

    async def _run_selection_task(self, text: str, index: int) -> dict[str, Any]:
        async with self._run_lock:
            started = datetime.now().isoformat()
            task = TaskRun(
                goal=text,
                mode="visible_browser_task",
                task_policy="visible_browser_task",
                browser_mode="native",
                requested_browser=self.state.requested_browser or "",
                effective_browser=self.state.active_browser or self.state.settings.preferred_browser,
            )
            self.state.add_task(task)
            self.state.update_task(task.task_id, state="running", started_at=started)
            self.state.set_status(f"Selecting result #{index}")
            self.state.set_selection_state(awaiting_selection=False)
            browser_tool = self.agent.tools.get("browser_tool") if self.agent else None
            if not browser_tool:
                return {"success": False, "error": "browser_tool unavailable", "summary": "Browser tool unavailable"}

            last_results = self.state.last_results or {}
            selector = last_results.get("selector") or "a[href], [role='link']"
            items = last_results.get("items") or []
            if index > len(items):
                collect = await browser_tool.execute(
                    "progressive_collect",
                    selector=selector,
                    limit=max(index, 8),
                    max_scrolls=6,
                    scroll_amount=900,
                )
                if collect.success and isinstance(collect.output, dict):
                    items = collect.output.get("items", [])
                    selector = collect.output.get("selector", selector)
                    self.state.set_selection_state(
                        last_results={
                            "items": items,
                            "selector": selector,
                            "page_url": collect.output.get("page_url", ""),
                            "query": self.state.last_query,
                            "source": "browser",
                        },
                        awaiting_selection=True,
                    )
            if index > len(items):
                summary = f"Only {len(items)} results available. Please choose a number within range."
                self.state.update_task(task.task_id, state="failed", finished_at=datetime.now().isoformat(), summary=summary, error=summary)
                self.state.add_message(ChatMessage(role="assistant", content=summary, task_id=task.task_id, status="failed"))
                return {"success": False, "summary": summary, "error": summary}

            result = await browser_tool.execute(
                "click_result_by_index",
                selector=selector,
                index=index,
                max_scrolls=6,
                scroll_amount=900,
            )
            success = bool(result.success)
            summary = (
                f"Opened result #{index}."
                if success
                else f"Failed to open result #{index}: {result.error}"
            )
            state = "done" if success else "failed"
            self.state.update_task(task.task_id, state=state, finished_at=datetime.now().isoformat(), summary=summary, error=None if success else result.error)
            self.state.add_message(ChatMessage(role="assistant", content=summary, task_id=task.task_id, status=state))
            return {"success": success, "summary": summary, "result": result.output if success else None, "error": result.error}

    async def _run_scroll_task(self, text: str, direction: str) -> dict[str, Any]:
        async with self._run_lock:
            started = datetime.now().isoformat()
            task = TaskRun(goal=text, mode="ui_automation", task_policy="desktop_automation_task")
            self.state.add_task(task)
            self.state.update_task(task.task_id, state="running", started_at=started)
            self.state.set_status(f"Scrolling {direction}")
            browser_tool = self.agent.tools.get("browser_tool") if self.agent else None
            computer_tool = self.agent.tools.get("computer_tool") if self.agent else None
            result = None
            if browser_tool and self.state.browser_session_ready:
                result = await browser_tool.execute("scroll_page", direction=direction, amount=900)
            elif computer_tool:
                size = await computer_tool.execute("get_screen_size")
                if size.success and isinstance(size.output, dict):
                    x = int(size.output.get("width", 1920) / 2)
                    y = int(size.output.get("height", 1080) / 2)
                    result = await computer_tool.execute("scroll", x=x, y=y, clicks=5, direction=direction)
            success = bool(result and result.success)
            summary = f"Scrolled {direction}." if success else f"Scroll failed: {result.error if result else 'no tool'}"
            state = "done" if success else "failed"
            self.state.update_task(task.task_id, state=state, finished_at=datetime.now().isoformat(), summary=summary, error=None if success else summary)
            self.state.add_message(ChatMessage(role="assistant", content=summary, task_id=task.task_id, status=state))
            return {"success": success, "summary": summary}

    async def _run_crawl_task(self, text: str) -> dict[str, Any]:
        async with self._run_lock:
            started = datetime.now().isoformat()
            task = TaskRun(goal=text, mode="visible_browser_task", task_policy="visible_browser_task")
            self.state.add_task(task)
            self.state.update_task(task.task_id, state="running", started_at=started)
            self.state.set_status("Crawling current page")
            browser_tool = self.agent.tools.get("browser_tool") if self.agent else None
            if not browser_tool:
                summary = "Browser tool unavailable."
                self.state.update_task(task.task_id, state="failed", finished_at=datetime.now().isoformat(), summary=summary, error=summary)
                self.state.add_message(ChatMessage(role="assistant", content=summary, task_id=task.task_id, status="failed"))
                return {"success": False, "summary": summary}

            selector = (self.state.last_results.get("selector") if self.state.last_results else "") or \
                "ytd-video-renderer, a#video-title, ytd-rich-item-renderer, div[data-qa-locator='product-item'], a[href], [role='link']"
            result = await browser_tool.execute(
                "progressive_collect",
                selector=selector,
                limit=10,
                max_scrolls=8,
                scroll_amount=900,
            )
            items = result.output.get("items", []) if isinstance(result.output, dict) else []
            self.state.set_selection_state(
                last_results={
                    "items": items,
                    "selector": result.output.get("selector", selector) if isinstance(result.output, dict) else selector,
                    "page_url": result.output.get("page_url", "") if isinstance(result.output, dict) else "",
                    "query": self.state.last_query,
                    "source": "browser",
                },
                awaiting_selection=bool(items),
            )
            summary = self._format_results_list(items, title="Crawl results")
            state = "done" if result.success else "failed"
            self.state.update_task(task.task_id, state=state, finished_at=datetime.now().isoformat(), summary=summary, error=result.error)
            self.state.add_message(ChatMessage(role="assistant", content=summary, task_id=task.task_id, status=state))
            return {"success": result.success, "summary": summary, "result": result.output}

    def _format_results_list(self, items: list[dict[str, Any]], title: str = "Results") -> str:
        if not items:
            return f"{title}: No results found."
        lines = [f"{title}:"]
        for item in items[:10]:
            idx = item.get("index") or items.index(item) + 1
            title_text = (item.get("title") or item.get("text") or "").strip()
            url = item.get("url") or item.get("href") or ""
            price = item.get("price") or ""
            line = f"{idx}. {title_text[:100]}"
            if price:
                line += f" — {price}"
            if url:
                line += f" ({url})"
            lines.append(line)
        lines.append("Reply with: open <number> / play <number>")
        return "\n".join(lines)
    async def _run_task(self, task: TaskRun, decision: OrchestrationDecision) -> dict[str, Any]:
        async with self._run_lock:
            started = datetime.now().isoformat()
            self.state.update_task(task.task_id, state="running", started_at=started)
            self.state.set_status(f"Working: {task.goal[:60]}")
            self._current_task = asyncio.current_task()

            try:
                if decision.mode == "direct_command" and decision.direct_command:
                    result = await self.agent.run_direct_command(
                        decision.direct_command,
                        task_id=task.task_id,
                        mode=decision.mode,
                    )
                else:
                    result = await self.agent.run_goal(
                        task.goal,
                        task_id=task.task_id,
                        mode=decision.mode,
                        conversation_context=self._conversation_context(),
                        browser_mode=decision.browser_mode,
                        requested_browser=decision.requested_browser,
                        task_policy=decision.task_policy,
                    )

                summary = result.get("summary") or ("Task completed." if result.get("success") else "Task failed.")
                final_state = "done" if result.get("success") else "failed"
                self.state.update_task(
                    task.task_id,
                    state=final_state,
                    finished_at=datetime.now().isoformat(),
                    summary=summary,
                    cost=result.get("cost", {}),
                    error=result.get("error"),
                )
                self.state.add_message(
                    ChatMessage(
                        role="assistant",
                        content=summary,
                        task_id=task.task_id,
                        status=final_state,
                    )
                )
                if self.telegram:
                    await self.telegram.send_message(summary)
                self.state.set_status("Ready")
                self.state.set_thinking("")
                self.state.set_result({
                    "task_id": task.task_id,
                    "goal": task.goal,
                    "state": final_state,
                    "summary": summary,
                    "cost": result.get("cost", {}),
                    "result": result.get("result") or result.get("reflection") or result.get("plan"),
                    "browser_mode": result.get("browser_mode", task.browser_mode),
                    "page_url": result.get("page_url", ""),
                    "page_title": result.get("page_title", ""),
                    "selected_result_index": result.get("selected_result_index"),
                    "extracted_items": result.get("extracted_items", []),
                    "default_browser": result.get("default_browser", self.state.settings.preferred_browser),
                    "requested_browser": result.get("requested_browser", task.requested_browser),
                    "active_browser": result.get("active_browser", task.effective_browser),
                    "browser_preflight": result.get("browser_preflight", ""),
                    "browser_reused": result.get("browser_reused", False),
                    "active_browser_source": result.get("active_browser_source", ""),
                    "browser_engine_in_use": result.get("browser_engine_in_use", self.state.browser_engine_in_use),
                    "browser_session_ready": result.get("browser_session_ready", self.state.browser_session_ready),
                    "browser_use_ready": result.get("browser_use_ready", self.state.browser_use_ready),
                    "browser_last_obstruction": result.get("browser_last_obstruction", self.state.browser_last_obstruction),
                    "browser_retry_reason": result.get("browser_retry_reason", self.state.browser_retry_reason),
                    "task_policy": result.get("task_policy", task.task_policy),
                    "answer_source": result.get("answer_source", ""),
                    "headless_used": result.get("headless_used", False),
                    "web_verification_used": result.get("web_verification_used", False),
                })
                self.state.task_policy = result.get("task_policy", task.task_policy)
                self.state.answer_source = result.get("answer_source", "")
                self.state.headless_used = bool(result.get("headless_used", False))
                self.state.web_verification_used = bool(result.get("web_verification_used", False))
                if result.get("browser_mode") or task.browser_mode or result.get("page_url"):
                    extracted = result.get("extracted_items", [])
                    self.state.set_browser_runtime(
                        mode=result.get("browser_mode", task.browser_mode),
                        progress="completed" if result.get("success") else "failed",
                        visible_action="done" if result.get("success") else "failed",
                        results_collected=len(extracted) if isinstance(extracted, list) else 0,
                        default_browser=result.get("default_browser", self.state.settings.preferred_browser),
                        requested_browser=result.get("requested_browser", task.requested_browser),
                        active_browser=result.get("active_browser", task.effective_browser),
                        browser_preflight=result.get("browser_preflight", ""),
                        browser_reused=result.get("browser_reused", False),
                        active_browser_source=result.get("active_browser_source", ""),
                        browser_engine_in_use=result.get("browser_engine_in_use", self.state.browser_engine_in_use),
                        browser_session_ready=result.get("browser_session_ready", self.state.browser_session_ready),
                        browser_use_ready=result.get("browser_use_ready", self.state.browser_use_ready),
                        browser_last_obstruction=result.get("browser_last_obstruction", self.state.browser_last_obstruction),
                        browser_retry_reason=result.get("browser_retry_reason", self.state.browser_retry_reason),
                    )
                    self.state.set_browser_runtime(
                        requested_browser="",
                        active_browser=self.state.settings.preferred_browser,
                    )
                return result
            except asyncio.CancelledError:
                self.state.update_task(
                    task.task_id,
                    state="cancelled",
                    finished_at=datetime.now().isoformat(),
                    summary="Task cancelled by user.",
                    error="cancelled",
                )
                self.state.add_message(
                    ChatMessage(
                        role="assistant",
                        content="Task cancelled by user.",
                        task_id=task.task_id,
                        status="cancelled",
                    )
                )
                if self.telegram:
                    await self.telegram.send_message("Task cancelled by user.")
                self.state.set_status("Cancelled")
                self.state.set_result({
                    "task_id": task.task_id,
                    "goal": task.goal,
                    "state": "cancelled",
                    "summary": "Task cancelled by user.",
                })
                self.state.set_browser_runtime(progress="cancelled", visible_action="cancelled", requested_browser="", active_browser=self.state.settings.preferred_browser)
                raise
            except Exception as exc:
                logger.exception("Task run failed")
                self.state.set_error(str(exc))
                self.state.update_task(
                    task.task_id,
                    state="failed",
                    finished_at=datetime.now().isoformat(),
                    summary=str(exc),
                    error=str(exc),
                )
                self.state.add_message(
                    ChatMessage(
                        role="assistant",
                        content=f"Task failed: {exc}",
                        task_id=task.task_id,
                        status="failed",
                    )
                )
                if self.telegram:
                    await self.telegram.send_message(f"Task failed: {exc}")
                self.state.set_status("Error")
                self.state.set_result({
                    "task_id": task.task_id,
                    "goal": task.goal,
                    "state": "failed",
                    "summary": f"Task failed: {exc}",
                })
                self.state.set_browser_runtime(progress="failed", visible_action="failed", requested_browser="", active_browser=self.state.settings.preferred_browser)
                return {"success": False, "error": str(exc), "summary": f"Task failed: {exc}"}
            finally:
                self._current_task = None

    def _conversation_context(self) -> str:
        # Recent chat messages
        messages = self.state.messages[-6:]
        chat_str = "\n".join(f"{m.role}: {m.content}" for m in messages)

        # Session state — current browser URL, past goals
        session_str = ""
        if self.agent and hasattr(self.agent, "loop") and hasattr(self.agent.loop, "session_state"):
            session_str = self.agent.loop.session_state.to_context_string()

        return "\n\n".join(filter(None, [session_str, chat_str]))

    def handle_loop_event(self, event_type: str, payload: dict[str, Any]) -> None:
        task_id = payload.get("task_id") or self.state.current_task_id or ""

        if event_type == "status":
            self.state.set_status(payload.get("status", self.state.status))
        elif event_type == "step":
            self.state.set_step(payload.get("text", ""))
        elif event_type == "planning":
            step_count = payload.get("step_count", 0)
            self.state.set_thinking(f"Plan ready with {step_count} steps")
        elif event_type == "progress":
            self.state.set_step(
                f"Step {payload.get('current_step', 0)}/{payload.get('total_steps', 0)}"
            )
        elif event_type == "thinking":
            self.state.set_thinking(payload.get("text", ""))
        elif event_type == "cost":
            self.state.set_cost(payload.get("text", ""))
        elif event_type == "error":
            self.state.set_error(payload.get("error", ""))
        elif event_type == "tool":
            self.state.add_tool_event(
                ToolEvent(
                    task_id=task_id,
                    tool=payload.get("tool", ""),
                    function=payload.get("function", ""),
                    params=payload.get("params", {}),
                    success=payload.get("success"),
                    duration_ms=payload.get("duration_ms", 0.0),
                    error=payload.get("error"),
                    output_preview=payload.get("output_preview", ""),
                    message=payload.get("message", ""),
                )
            )
        elif event_type == "browser":
            self.state.set_browser_runtime(
                mode=payload.get("browser_mode"),
                progress=payload.get("progress"),
                default_browser=payload.get("default_browser"),
                requested_browser=payload.get("requested_browser"),
                active_browser=payload.get("active_browser"),
                browser_preflight=payload.get("browser_preflight"),
                browser_reused=payload.get("browser_reused"),
                active_browser_source=payload.get("active_browser_source"),
                browser_engine_in_use=payload.get("browser_engine_in_use"),
                browser_session_ready=payload.get("browser_session_ready"),
                browser_use_ready=payload.get("browser_use_ready"),
                browser_last_obstruction=payload.get("browser_last_obstruction"),
                browser_retry_reason=payload.get("browser_retry_reason"),
                visible_action=payload.get("visible_action"),
                results_collected=payload.get("results_collected"),
            )
            if "last_results" in payload:
                self.state.set_selection_state(
                    last_results=payload.get("last_results"),
                    awaiting_selection=payload.get("awaiting_selection"),
                    last_query=payload.get("last_query"),
                )

    async def request_stop(self) -> None:
        if self.agent:
            self.agent.request_stop()
            bash_tool = self.agent.tools.get("bash_tool")
            if bash_tool and hasattr(bash_tool, "cancel_current"):
                try:
                    await bash_tool.cancel_current()
                except Exception:
                    pass
        if self._current_task and not self._current_task.done():
            self._current_task.cancel()

    async def shutdown(self) -> None:
        if self._telegram_task and not self._telegram_task.done():
            if self.telegram:
                self.telegram.stop()
            self._telegram_task.cancel()
        if self._wake_task and not self._wake_task.done():
            if self.stt:
                self.stt.stop()
            self._wake_task.cancel()
        if self.agent:
            await self.agent.shutdown()


class NovaAppController:
    def __init__(self, settings_manager: Optional[SettingsManager] = None,
                 enable_voice_listener: bool = True):
        self.settings_manager = settings_manager or SettingsManager()
        self.enable_voice_listener = enable_voice_listener
        self.state = RuntimeState(self.settings_manager.get_runtime_settings())
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._runtime: Optional[_AsyncRuntime] = None
        self._ready = threading.Event()

    def start(self) -> None:
        if self._thread:
            return
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=30)

    def _thread_main(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._runtime = _AsyncRuntime(
            self.settings_manager,
            self.state,
            enable_voice_listener=self.enable_voice_listener,
        )
        self._loop.run_until_complete(self._runtime.initialize())
        self._ready.set()
        self._loop.run_forever()

        pending = asyncio.all_tasks(self._loop)
        for task in pending:
            task.cancel()
        try:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self._loop.run_until_complete(self._runtime.shutdown())
        finally:
            self._loop.close()

    def submit_message(self, text: str) -> concurrent.futures.Future:
        self.start()
        return asyncio.run_coroutine_threadsafe(
            self._runtime.handle_user_message(text),
            self._loop,
        )

    def update_setting(self, key: str, value: Any) -> concurrent.futures.Future:
        self.start()
        return asyncio.run_coroutine_threadsafe(
            self._runtime.update_setting(key, value),
            self._loop,
        )

    def stop_active_task(self) -> concurrent.futures.Future:
        self.start()
        return asyncio.run_coroutine_threadsafe(
            self._runtime.request_stop(),
            self._loop,
        )

    def snapshot(self) -> dict[str, Any]:
        return self.state.snapshot()

    def shutdown(self) -> None:
        if not self._thread or not self._loop or not self._runtime:
            return
        future = asyncio.run_coroutine_threadsafe(self._runtime.shutdown(), self._loop)
        try:
            future.result(timeout=10)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
