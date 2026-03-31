"""
NOVA Core Loop
OODA: Observe → Orient → Decide → Act → Verify → Replan
Enhanced: self-correction, stuck detection, session logging, context compression
"""
import asyncio
import re
import time
import uuid
from datetime import datetime
from typing import Callable, Optional
from loguru import logger

from tools.computer import ComputerTool
from tools.bash import BashTool
from tools.browser import BrowserTool
from tools.file import FileTool
from tools.system import SystemTool
from tools.git import GitTool
from tools.reveng import ReverseEngineerTool
from vision.screen import ScreenReader
from core.reasoner import Reasoner
from memory.memory import ShortTermMemory, LongTermMemory, CheckpointManager, SessionJournal, SessionState
from tracking.cost import CostTracker
from utils.session_logger import SessionLogger

import yaml

config = yaml.safe_load(open("config.yaml"))
SAFETY_KEYWORDS = config["safety"]["confirm_required"]
VISION_ONLY_UI = config["features"].get("vision_only_ui_tools", True)
UI_TOOLS = {"computer_tool", "browser_tool"}


class NOVALoop:

    MAX_ITERATIONS = config["limits"]["max_iterations"]
    MAX_RETRIES = config["limits"]["max_retries_per_step"]
    STUCK_THRESHOLD = 2  # same state 2x → try different approach

    def __init__(self, tts=None, overlay=None, event_handler: Optional[Callable] = None,
                 settings_provider: Optional[Callable] = None, cost_tracker: Optional[CostTracker] = None,
                 reasoner: Optional[Reasoner] = None, short_mem: Optional[ShortTermMemory] = None,
                 long_mem: Optional[LongTermMemory] = None, checkpoints: Optional[CheckpointManager] = None,
                 journal: Optional[SessionJournal] = None, tools: Optional[dict] = None):
        self.cost_tracker = cost_tracker or CostTracker(
            limit_usd=config["limits"]["session_cost_limit_usd"]
        )
        self.reasoner = reasoner or Reasoner(self.cost_tracker)
        self.vision = ScreenReader()
        self.short_mem = short_mem or ShortTermMemory()
        self.long_mem = long_mem or LongTermMemory()
        self.checkpoints = checkpoints or CheckpointManager()
        self.journal = journal or SessionJournal()
        self.session_state = SessionState()  # session-এর মধ্যে browser/app context
        self.session_log = SessionLogger()
        self.tts = tts
        self.overlay = overlay
        self.event_handler = event_handler
        self.settings_provider = settings_provider
        self._stop_requested = False

        # Load recent journal entries into short-term memory (warm context)
        if config["features"].get("session_journal") and not short_mem:
            recent = self.journal.get_recent(n=5)
            if recent:
                self.short_mem.load_from_journal(recent)
                logger.info(f"Loaded {len(recent)} journal entries into warm context")

        # Tools — all available tools
        self.tools = tools or {
            "computer_tool": ComputerTool(),
            "bash_tool": BashTool(),
            "browser_tool": BrowserTool(
                headless_override=self._settings().browser_headless if self.settings_provider else None,
                browser_preference=self._settings().preferred_browser if self.settings_provider else "chromium",
            ),
            "file_tool": FileTool(),
            "system_tool": SystemTool(),
            "git_tool": GitTool(),
            "reveng_tool": ReverseEngineerTool(),
        }

        # Optional: smart browser
        if config["features"].get("smart_browser"):
            try:
                from tools.smart_browser import SmartBrowserTool
                self.tools["smart_browser_tool"] = SmartBrowserTool()
            except ImportError:
                logger.warning("SmartBrowserTool not available (browser-use not installed)")

        logger.info(f"NOVALoop initialized with {len(self.tools)} tools")

    def request_stop(self):
        """Gracefully stop current task"""
        self._stop_requested = True
        logger.info("Stop requested")
        self._emit("status", status="Stopping...")

    def _settings(self):
        if self.settings_provider:
            return self.settings_provider()
        return None

    def _emit(self, event_type: str, **payload):
        if self.event_handler:
            try:
                self.event_handler(event_type, payload)
            except Exception as e:
                logger.warning(f"Event handler failed: {e}")

    def _preview_output(self, output) -> str:
        return str(output)[:240]

    def _is_browser_step(self, step: dict) -> bool:
        tool_hint = (step.get("tool_hint") or "").lower()
        return "browser" in tool_hint

    def _browser_semantic_verify(self, action: dict, result_output) -> dict | None:
        if action.get("tool") != "browser_tool":
            return None
        if not isinstance(result_output, dict):
            return None
        function_name = action.get("function", "")
        current_url = str(result_output.get("url", "") or result_output.get("page_url", "")).strip()
        title = str(result_output.get("title", "") or result_output.get("page_title", "")).strip()
        visible_action = str(result_output.get("visible_action", "")).strip()
        extracted_items = result_output.get("items") or result_output.get("extracted_items") or []
        selected_index = result_output.get("selected_result_index") or result_output.get("selected_index")
        typed_value = str(result_output.get("typed_value", "")).strip()
        page_text = str(result_output.get("text", "")).strip()

        # headless_fetch — text বা items থাকলে success
        if function_name == "headless_fetch":
            if extracted_items or page_text:
                what = f"{len(extracted_items)} items" if extracted_items else f"{len(page_text)} chars of text"
                return {
                    "success": True,
                    "expected_met": True,
                    "what_changed": f"Headless fetch: {what} from {current_url or title}",
                    "semantic": True,
                }
            if current_url:
                return {
                    "success": True,
                    "expected_met": True,
                    "what_changed": f"Headless fetch completed: {current_url}",
                    "semantic": True,
                }
            return {"success": False, "expected_met": False, "error_detected": "headless_fetch returned no data"}

        if function_name == "navigate" and current_url:
            return {
                "success": True,
                "expected_met": True,
                "what_changed": f"Browser is now at {current_url} ({title})",
                "semantic": True,
            }
        if function_name in {"query_elements", "progressive_collect"} and extracted_items:
            return {
                "success": True,
                "expected_met": True,
                "what_changed": f"Collected {len(extracted_items)} browser results",
                "semantic": True,
            }
        if function_name == "click_result_by_index" and selected_index is not None:
            return {
                "success": True,
                "expected_met": True,
                "what_changed": f"Clicked result #{selected_index}",
                "semantic": True,
            }
        if function_name == "type_in" and typed_value:
            return {
                "success": True,
                "expected_met": True,
                "what_changed": f"Input field updated with {typed_value[:80]}",
                "semantic": True,
            }
        if function_name in {"click", "wait_for_element", "find_and_click_by_text_or_role", "dismiss_obstructions"} and visible_action:
            return {
                "success": True,
                "expected_met": True,
                "what_changed": visible_action,
                "semantic": True,
            }
        return None

    def _smart_browser_verified(self, step: dict, action: dict, result_output) -> bool:
        if not isinstance(result_output, dict):
            return False
        if not result_output.get("attempted"):
            return False
        if not result_output.get("session_ready") or not result_output.get("browser_state_available"):
            return False
        if result_output.get("extracted_items"):
            return True
        if result_output.get("page_url") or result_output.get("page_title"):
            expected_text = f"{step.get('description', '')} {step.get('expected_result', '')} {action.get('params', {})}".lower()
            haystack = " ".join(
                str(result_output.get(key, "")).lower()
                for key in ["page_url", "page_title", "summary"]
            )
            for token in ["youtube", "daraz", "chatgpt", "login", "flight", "search", "travel", "google"]:
                if token in expected_text and token in haystack:
                    return True
            if expected_text and any(word in haystack for word in expected_text.split()[:4]):
                return True
        return False

    async def _smart_browser_fallback(self, step: dict, action: dict, error: str) -> dict | None:
        smart_tool = self.tools.get("smart_browser_tool")
        if not smart_tool:
            return None
        if action.get("tool") != "browser_tool":
            return None
        if action.get("function") not in {"click", "type_in", "wait_for_element"}:
            return None
        lowered_error = (error or "").lower()
        if not any(token in lowered_error for token in ["timeout", "locator", "intercepts pointer events", "another element", "modal", "overlay", "dialog"]):
            return None

        task_text = (
            f"Current web step: {step.get('description', '')}. "
            f"Previous browser action failed with error: {error}. "
            f"Use the browser naturally, complete this step safely, and summarize what changed."
        )
        self._emit(
            "browser",
            task_id="",
            browser_mode="browser_semantic_assist",
            progress="assist_requested",
            visible_action="native browser retry escalated to browser-use assist",
            browser_engine_in_use="browser-use",
            browser_retry_reason=error[:240],
        )
        result = await smart_tool.execute("run_web_task", task=task_text)
        if result.success and self._smart_browser_verified(step, action, result.output):
            return {
                "success": True,
                "action": {
                    "tool": "smart_browser_tool",
                    "function": "run_web_task",
                    "params": {"task": task_text},
                },
                "result": str(result.output)[:200],
                "duration_ms": 0.0,
                "page_url": result.output.get("page_url", "") if isinstance(result.output, dict) else "",
                "page_title": result.output.get("page_title", "") if isinstance(result.output, dict) else "",
                "extracted_items": result.output.get("extracted_items", []) if isinstance(result.output, dict) else [],
                "browser_mode": "browser_semantic_assist",
                "active_browser": result.output.get("active_browser", "") if isinstance(result.output, dict) else "",
            }
        if result.output and isinstance(result.output, dict):
            self._emit(
                "browser",
                task_id="",
                browser_mode="browser_semantic_assist",
                progress="assist_skipped",
                visible_action="browser-use assist not verified",
                browser_engine_in_use="browser-use",
                browser_session_ready=result.output.get("session_ready"),
                browser_use_ready=result.output.get("browser_state_available"),
                browser_retry_reason=result.error or error[:240],
            )
        return None

    async def run_browser_goal_with_smart_agent(self, goal: str, task_id: Optional[str] = None,
                                                mode: str = "research", conversation_context: str = "") -> dict:
        task_id = task_id or str(uuid.uuid4())[:8]
        smart_tool = self.tools.get("smart_browser_tool")
        if not smart_tool:
            return await self.run(goal, mode=mode, task_id=task_id, conversation_context=conversation_context)
        if hasattr(smart_tool, "set_event_callback"):
            smart_tool.set_event_callback(lambda event_type, payload: self._emit(event_type, task_id=task_id, **payload))
        self._emit("browser", task_id=task_id, browser_mode="browser_semantic_assist", progress="starting", visible_action="planning", results_collected=0, browser_engine_in_use="browser-use")
        start_time = time.time()
        result = await smart_tool.execute("run_web_task", task=goal)
        duration_ms = (time.time() - start_time) * 1000
        self._emit(
            "tool",
            task_id=task_id,
            tool="smart_browser_tool",
            function="run_web_task",
            params={"task": goal},
            success=result.success,
            duration_ms=duration_ms,
            error=result.error,
            output_preview=self._preview_output(result.output),
            message="browser-use primary web execution",
        )
        output = result.output if isinstance(result.output, dict) else {}
        verified = result.success and self._smart_browser_verified({"description": goal, "expected_result": goal}, {"tool": "smart_browser_tool"}, output)
        summary = output.get("summary") or (str(result.output)[:220] if result.success else result.error or "Browser task failed")
        report = {
            "task_id": task_id,
            "goal": goal,
            "mode": mode,
            "steps_completed": 1,
            "step_stats": {"total": 1, "passed": 1 if result.success else 0, "failed": 0 if result.success else 1},
            "success": verified,
            "error": None if verified else (result.error or output.get("summary", "browser-use result not verified")),
            "cost": self.cost_tracker.report(),
            "summary": summary,
            "result": output,
            "page_url": output.get("page_url", ""),
            "page_title": output.get("page_title", ""),
            "selected_result_index": output.get("selected_result_index"),
            "extracted_items": output.get("extracted_items", []),
            "active_browser": output.get("active_browser", ""),
            "browser_engine_in_use": "browser-use",
            "browser_session_ready": output.get("session_ready", False),
            "browser_use_ready": output.get("browser_state_available", False),
            "browser_retry_reason": "" if verified else (result.error or "browser-use result not verified"),
        }
        self._emit(
            "browser",
            task_id=task_id,
            browser_mode="browser_semantic_assist",
            progress="completed" if verified else "failed",
            visible_action="done" if verified else "failed",
            results_collected=len(report["extracted_items"]),
            browser_engine_in_use="browser-use",
            browser_session_ready=output.get("session_ready", False),
            browser_use_ready=output.get("browser_state_available", False),
            browser_retry_reason="" if verified else (result.error or "browser-use result not verified"),
        )
        return report

    def _step_requires_data(self, step: dict) -> bool:
        text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
        non_extracting_intents = [
            "sort", "filter", "select", "choose", "open", "navigate", "click", "press",
            "সাজাও", "সোর্ট", "ফিল্টার", "নির্বাচন", "খুলো", "নেভিগেট", "ক্লিক", "চাপো",
        ]
        if any(word in text for word in non_extracting_intents):
            return False
        keywords = [
            "collect", "extract", "list", "price", "name", "data", "summary",
            "সংগ্রহ", "তালিকা", "দাম", "নাম", "তথ্য", "সারসংক্ষেপ",
        ]
        return any(word in text for word in keywords)

    def _step_requires_target_interaction(self, step: dict) -> bool:
        text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
        keywords = [
            "result", "video", "play", "click", "open item", "select item",
            "রেজাল্ট", "ভিডিও", "প্লে", "ক্লিক", "খুলো", "নির্বাচন",
        ]
        return any(word in text for word in keywords) and self._extract_result_index(step) is not None

    def _action_is_non_extracting(self, action: dict) -> bool:
        fn = action.get("function", "")
        # screenshot থেকে data বের হয় না; browser_tool extract functions required
        return fn in {"click", "click_at", "hover", "scroll_page", "scroll_to",
                      "wait_for_element", "wait_for_text", "wait_for_network_idle",
                      "screenshot", "get_screenshot"}

    def _step_requires_submit_after_typing(self, step: dict, action: dict) -> bool:
        if action.get("tool") != "browser_tool" or action.get("function") != "type_in":
            return False
        text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
        return any(word in text for word in ["search করো", "সার্চ করো", "submit search", "টাইপ করে সার্চ", "লিখে সার্চ"])

    async def _native_browser_guard(self, task_id: str, action: dict) -> None:
        if action.get("tool") != "browser_tool":
            return
        if action.get("function") not in {"click", "type_in", "wait_for_element", "find_and_click_by_text_or_role"}:
            return
        dismiss = await self.tools["browser_tool"].execute("dismiss_obstructions")
        output = dismiss.output if isinstance(dismiss.output, dict) else {}
        if dismiss.success and output.get("dismissed"):
            reason = output.get("reason", "overlay dismissed")
            self._emit(
                "browser",
                task_id=task_id,
                browser_mode="native",
                progress="guard",
                visible_action=reason,
                browser_engine_in_use="native",
                browser_last_obstruction=reason,
                browser_retry_reason="retrying after overlay dismissal",
            )

    def _extract_result_index(self, step: dict) -> int | None:
        text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
        ordinal_map = {
            "first": 1, "1st": 1, "১": 1, "১ম": 1, "প্রথম": 1,
            "second": 2, "2nd": 2, "২": 2, "২য়": 2, "দ্বিতীয়": 2,
            "third": 3, "3rd": 3, "৩": 3, "৩য়": 3, "তৃতীয়": 3,
            "fourth": 4, "4th": 4, "৪": 4, "৪র্থ": 4, "চতুর্থ": 4,
        }
        for token, value in ordinal_map.items():
            if token in text and ("result" in text or "video" in text or "item" in text or "লিস্ট" in text or "নাম্বার" in text):
                return value
        match = re.search(r"\b(\d+)(?:st|nd|rd|th)?\b", text)
        if match and ("result" in text or "video" in text or "item" in text or "লিস্ট" in text or "নাম্বার" in text):
            return int(match.group(1))
        return None

    def _emit_browser_runtime(self, task_id: str, action: str, result_output) -> None:
        if not isinstance(result_output, dict):
            return
        items = result_output.get("items") or result_output.get("extracted_items") or []
        selected_index = result_output.get("selected_result_index") or result_output.get("selected_index")
        last_results = None
        awaiting_selection = None
        if items:
            last_results = {
                "items": items,
                "selector": result_output.get("selector", ""),
                "page_url": result_output.get("page_url", ""),
                "query": result_output.get("search_query", ""),
                "source": "browser",
            }
            awaiting_selection = True
        if selected_index is not None:
            awaiting_selection = False
        self._emit(
            "browser",
            task_id=task_id,
            browser_mode=result_output.get("browser_mode"),
            progress=result_output.get("progress", "running"),
            active_browser=result_output.get("active_browser"),
            visible_action=result_output.get("visible_action", action),
            results_collected=result_output.get("results_collected"),
            browser_engine_in_use=result_output.get("browser_engine_in_use"),
            browser_session_ready=result_output.get("browser_session_ready"),
            browser_use_ready=result_output.get("browser_use_ready"),
            browser_last_obstruction=result_output.get("browser_last_obstruction"),
            browser_retry_reason=result_output.get("browser_retry_reason"),
            last_results=last_results,
            awaiting_selection=awaiting_selection,
            last_query=result_output.get("search_query", ""),
        )

    def _browser_output_fields(self, result_output) -> dict:
        if not isinstance(result_output, dict):
            return {}
        extracted_items = result_output.get("items") or result_output.get("extracted_items") or []
        if not extracted_items and result_output.get("selected_item"):
            extracted_items = [result_output["selected_item"]]
        return {
            "page_url": result_output.get("page_url", ""),
            "page_title": result_output.get("page_title", ""),
            "selected_result_index": result_output.get("selected_result_index") or result_output.get("selected_index"),
            "extracted_items": extracted_items,
            "browser_mode": result_output.get("browser_mode", "native") if result_output.get("page_url") or result_output.get("page_title") else "",
            "active_browser": result_output.get("active_browser", ""),
            "browser_engine_in_use": result_output.get("browser_engine_in_use", ""),
            "browser_session_ready": result_output.get("browser_session_ready", False),
            "browser_use_ready": result_output.get("browser_use_ready", False),
            "browser_last_obstruction": result_output.get("browser_last_obstruction", ""),
            "browser_retry_reason": result_output.get("browser_retry_reason", ""),
        }

    def _maybe_upgrade_browser_action(self, step: dict, action: dict) -> dict:
        if action.get("tool") != "browser_tool":
            return action
        if action.get("function") == "type_in":
            search_text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
            if any(word in search_text for word in ["search", "সার্চ", "খুঁজে", "খুঁজো"]) and action.get("params", {}).get("text"):
                return {
                    **action,
                    "function": "search_text",
                    "reasoning": "Search intent should submit the typed query instead of only filling the box.",
                }
        if action.get("function") not in {"click", "query_elements", "scroll_page", "scroll_to"}:
            return action
        text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
        if any(word in text for word in ["sort", "filter", "dropdown", "select option", "low to high", "price low", "সাজাও", "সোর্ট", "ফিল্টার", "ড্রপডাউন", "নির্বাচন"]):
            sort_text = "Sort"
            if any(word in text for word in ["low to high", "price low", "কম থেকে বেশি", "কম দামে", "low"]):
                sort_text = "Low to High"
            return {
                **action,
                "function": "find_and_click_by_text_or_role",
                "params": {"text": sort_text, "role": "button"},
                "reasoning": "Sorting/filtering step should prefer visible sort controls over collecting results.",
            }
        result_index = self._extract_result_index(step)
        result_selector = "a[href], ytd-video-renderer, div[data-qa-locator='product-item'], [role='link']"
        if any(word in text for word in ["youtube", "video", "ভিডিও", "প্লে"]):
            result_selector = "ytd-video-renderer, a#video-title, ytd-rich-item-renderer"
        if any(word in text for word in ["product", "price", "দাম", "প্রোডাক্ট", "daraz", "amazon", "shop", "জুতা"]):
            result_selector = "div[data-qa-locator='product-item'], [data-qa-locator='product-item'], article, .gridItem--Yd0sa, a[href*='/products/']"
        if result_index and ("result" in text or "video" in text or "play" in text or "ক্লিক" in text or "প্লে" in text):
            return {
                **action,
                "function": "click_result_by_index",
                "params": {
                    "selector": result_selector,
                    "index": result_index,
                    "max_scrolls": 8,
                    "scroll_amount": 900,
                },
                "reasoning": "Need to find and click a numbered result with progressive scrolling.",
            }
        if any(word in text for word in ["scroll", "খুঁজ", "search results", "result list", "তালিকা", "collect", "extract", "দাম", "product"]):
            return {
                **action,
                "function": "progressive_collect",
                "params": {
                    "selector": result_selector,
                    "limit": 10,
                    "max_scrolls": 8,
                    "scroll_amount": 900,
                },
                "reasoning": "Need to collect visible results progressively while scrolling.",
            }
        return action

    async def _speak(self, text: str):
        settings = self._settings()
        if self.tts and (not settings or settings.voice_output_enabled):
            await self.tts.speak_async(text)
        logger.info(f"[NOVA] {text}")

    async def _needs_confirmation(self, action: dict) -> bool:
        settings = self._settings()
        if settings and settings.autonomy_mode == "full_auto":
            self._emit(
                "tool",
                tool=action.get("tool", ""),
                function=action.get("function", ""),
                params=action.get("params", {}),
                message="Risk reviewed under full-auto policy",
            )
            return False
        action_str = str(action).lower()
        return any(kw.lower() in action_str for kw in SAFETY_KEYWORDS)

    async def _get_confirmation(self, action: dict) -> bool:
        await self._speak(f"সতর্কতা: এই কাজটা করতে চাই — {action.get('function', '')}। করব?")
        print(f"\n⚠️  Confirm? (y/n): ", end="", flush=True)
        try:
            answer = input().strip().lower()
            return answer in ["y", "yes", "হ্যাঁ", "ha"]
        except EOFError:
            return False

    async def run(self, goal: str, mode: str = "agent", task_id: Optional[str] = None,
                  conversation_context: str = "", preplanned_steps: Optional[list] = None) -> dict:
        task_id = task_id or str(uuid.uuid4())[:8]
        self._stop_requested = False
        logger.info(f"Task {task_id}: {goal}")
        self.session_log.log_event("goal_start", {"task_id": task_id, "goal": goal})
        await self._speak(f"ঠিক আছে, শুরু করছি: {goal}")
        self._emit("status", task_id=task_id, status=f"Planning: {goal[:60]}")

        if self.overlay:
            self.overlay.update_status(f"Planning: {goal[:40]}")

        # Find similar past patterns
        similar_patterns = []
        if not preplanned_steps and config["features"].get("long_term_memory"):
            try:
                similar_patterns = await self.long_mem.find_similar(goal)
            except Exception as e:
                logger.warning(f"Pattern search failed: {e}")

        # Session state context — current browser/app যোগ করো
        state_context = self.session_state.to_context_string()
        full_context = "\n\n".join(filter(None, [state_context, conversation_context]))

        # Goal decompose (with pattern context)
        steps = preplanned_steps or await self.reasoner.decompose_goal(
            goal,
            similar_patterns=similar_patterns,
            execution_mode=mode,
            conversation_context=full_context,
        )
        logger.info(f"{len(steps)} steps planned")
        self._emit("planning", task_id=task_id, step_count=len(steps), steps=steps)

        # Checkpoint save
        self.checkpoints.save(task_id, goal, steps, 0)

        results = []
        overall_success = True
        step_stats = {"total": len(steps), "passed": 0, "failed": 0}

        for i, step in enumerate(steps):
            if self._stop_requested:
                logger.info("Task stopped by user")
                await self._speak("কাজ বন্ধ করলাম।")
                break

            logger.info(f"Step {i+1}/{len(steps)}: {step.get('description', '')}")
            await self._speak(f"Step {i+1}: {step.get('description', '')}")
            self._emit("progress", task_id=task_id, current_step=i + 1, total_steps=len(steps))
            self._emit(
                "step",
                task_id=task_id,
                text=f"Step {i+1}/{len(steps)}: {step.get('description', '')[:80]}",
            )
            self._emit("cost", task_id=task_id, text=self.cost_tracker.live_status())

            if self.overlay:
                self.overlay.update_step(i+1, len(steps), step.get("description", ""))
                self.overlay.update_cost(self.cost_tracker.live_status())

            step_result = await self._execute_step(step, goal, similar_patterns, task_id=task_id)
            results.append(step_result)
            self.checkpoints.save(task_id, goal, steps, i + 1)

            if step_result.get("success"):
                step_stats["passed"] += 1
            else:
                step_stats["failed"] += 1
                logger.warning(f"Step {i+1} failed after retries")
                overall_success = False

            # Context compression check — every 10 steps
            if (i + 1) % 10 == 0 and self.short_mem.get_all():
                history_str = self.short_mem.to_context_string(20)
                if history_str.count('\n') > self.reasoner.COMPRESS_THRESHOLD:
                    await self.reasoner.compress_history(history_str, goal)

            # Print cost every 5 steps
            if (i + 1) % 5 == 0:
                print(f"  📊 {self.cost_tracker.live_status()}")

        # Done
        self.checkpoints.delete(task_id)
        await self.long_mem.save_pattern(goal, results, overall_success)

        # Session state update — browser URL/page মনে রাখো
        browser_report = self._collect_browser_report_fields(results)
        if browser_report.get("page_url"):
            self.session_state.update_browser(
                url=browser_report["page_url"],
                title=browser_report.get("page_title", "")
            )
        self.session_state.record_goal(
            goal=goal,
            success=overall_success,
            summary=self._build_summary(goal, results, overall_success, step_stats)[:120],
        )

        # Journal record
        if config["features"].get("session_journal"):
            cost_report = self.cost_tracker.report()
            summary = self._build_summary(goal, results, overall_success, step_stats)
            self.journal.record(
                goal=goal,
                result={"steps_completed": len(results), **step_stats},
                cost_usd=cost_report.get("total_cost_usd", 0.0),
                success=overall_success,
                summary=summary,
                mode=mode,
                task_id=task_id,
            )

        self.session_log.log_event("goal_end", {
            "task_id": task_id, "goal": goal,
            "success": overall_success, "steps": step_stats
        })

        # Final cost update
        if self.overlay:
            self.overlay.update_cost(self.cost_tracker.live_status())
            self.overlay.update_status("Ready")
        self._emit("cost", task_id=task_id, text=self.cost_tracker.live_status())
        self._emit("status", task_id=task_id, status="Ready")

        summary = self._build_summary(goal, results, overall_success, step_stats)
        browser_report = self._collect_browser_report_fields(results)
        report = {
            "task_id": task_id,
            "goal": goal,
            "mode": mode,
            "steps_completed": len(results),
            "step_stats": step_stats,
            "success": overall_success,
            "cost": self.cost_tracker.report(),
            "summary": summary,
            **browser_report,
        }

        await self._speak(f"কাজ শেষ! {self.cost_tracker.live_status()}")
        self.cost_tracker.print_report()

        return report

    async def run_direct_command(self, command: str, task_id: Optional[str] = None,
                                 mode: str = "direct_command") -> dict:
        task_id = task_id or str(uuid.uuid4())[:8]
        self._stop_requested = False
        self._emit("status", task_id=task_id, status=f"Running command: {command[:60]}")
        self._emit("thinking", task_id=task_id, text="Direct command mode bypassed agent decomposition")

        tool_name = "bash_tool"
        function_name = "run"
        params = {"command": command}
        start_time = time.time()
        result = await self.tools[tool_name].execute(function_name, **params)
        duration_ms = (time.time() - start_time) * 1000
        cost_report = self.cost_tracker.report()

        self.session_log.log_action(
            tool=tool_name,
            function=function_name,
            params=params,
            success=result.success,
            error=result.error,
            duration_ms=duration_ms,
            cost_usd=cost_report.get("total_cost_usd", 0.0),
        )
        self.short_mem.add({
            "tool": tool_name,
            "function": function_name,
            "params": params,
            "success": result.success,
            "error": result.error,
            "duration_ms": round(duration_ms, 1),
        })
        self._emit(
            "tool",
            task_id=task_id,
            tool=tool_name,
            function=function_name,
            params=params,
            success=result.success,
            error=result.error,
            duration_ms=duration_ms,
            output_preview=self._preview_output(result.output),
            message="Direct command executed",
        )

        stdout = ""
        if isinstance(result.output, dict):
            stdout = result.output.get("stdout", "").strip()
        summary = stdout[:240] if stdout else (result.error or f"Command finished with exit code {result.output.get('exit_code')}" if isinstance(result.output, dict) else "Command finished")
        report = {
            "task_id": task_id,
            "goal": command,
            "mode": mode,
            "steps_completed": 1,
            "step_stats": {"total": 1, "passed": 1 if result.success else 0, "failed": 0 if result.success else 1},
            "success": result.success,
            "error": result.error,
            "cost": cost_report,
            "summary": summary,
            "result": result.output,
        }
        if config["features"].get("session_journal"):
            self.journal.record(
                goal=command,
                result={"steps_completed": 1, "stdout": stdout},
                cost_usd=cost_report.get("total_cost_usd", 0.0),
                success=result.success,
                summary=summary,
                mode=mode,
                task_id=task_id,
            )
        self._emit("status", task_id=task_id, status="Ready")
        self._emit("cost", task_id=task_id, text=self.cost_tracker.live_status())
        return report

    def _build_summary(self, goal: str, results: list, success: bool, step_stats: dict) -> str:
        if success:
            last_result = ""
            for entry in reversed(results):
                if entry.get("result"):
                    last_result = str(entry["result"])[:220]
                    break
            return (
                f"Completed '{goal}' with {step_stats['passed']}/{step_stats['total']} successful steps. "
                + (f" Result: {last_result}. " if last_result else "")
                + f"{self.cost_tracker.live_status()}"
            )
        last_error = ""
        for entry in reversed(results):
            if entry.get("error"):
                last_error = entry["error"]
                break
        return (
            f"Failed '{goal}' after {step_stats['failed']} failed steps."
            + (f" Last error: {last_error}" if last_error else "")
        )

    def _collect_browser_report_fields(self, results: list) -> dict:
        report = {
            "browser_mode": "",
            "page_url": "",
            "page_title": "",
            "selected_result_index": None,
            "extracted_items": [],
            "browser_engine_in_use": "",
            "browser_session_ready": False,
            "browser_use_ready": False,
            "browser_last_obstruction": "",
            "browser_retry_reason": "",
        }
        for entry in results:
            for key in report:
                value = entry.get(key)
                if value or (key == "selected_result_index" and value is not None):
                    report[key] = value
        return report

    def _format_search_results(self, items: list, title: str = "ফলাফল",
                               page_text: str = "", page_url: str = "") -> str:
        """Browser search results সুন্দরভাবে format করো"""
        lines = []
        if items:
            lines.append(f"=== {title} ({len(items)}টি) ===")
            for i, item in enumerate(items[:15], 1):
                text = item.get("text", "").strip()[:120]
                href = item.get("href", "")
                aria = item.get("aria_label", "").strip()[:60]
                label = text or aria or f"Item {i}"
                if href:
                    lines.append(f"{i}. {label} → {href[:100]}")
                else:
                    lines.append(f"{i}. {label}")
        elif page_text:
            # headless_fetch text-only result
            header = f"=== {title} ==="
            if page_url:
                header += f" [{page_url[:80]}]"
            lines.append(header)
            # Show first 1500 chars cleanly
            lines.append(page_text[:1500])
        return "\n".join(lines) if lines else ""

    def _format_similar_patterns(self, patterns: list) -> str:
        """Similar patterns-কে context string-এ convert করো"""
        if not patterns:
            return "কোনো similar pattern নেই।"
        lines = []
        for p in patterns[:2]:
            status = "সফল" if p.get("success") else "ব্যর্থ"
            steps_preview = " → ".join(
                s.get("description", "")[:20] for s in p.get("steps", [])[:2]
            )
            lines.append(f'• "{p.get("goal", "")[:32]}" ({status}): {steps_preview}')
        return "\n".join(lines)

    def _tool_catalog_for_step(self, step: dict) -> str:
        tool_hint = (step.get("tool_hint") or "").lower()
        is_browser = self._is_browser_step(step)
        preferred = []
        if is_browser:
            preferred = ["browser_tool", "smart_browser_tool", "computer_tool", "bash_tool", "file_tool"]
        elif "computer" in tool_hint or "ui" in tool_hint:
            preferred = ["computer_tool", "browser_tool", "bash_tool", "file_tool"]
        elif "bash" in tool_hint or "system" in tool_hint:
            preferred = ["bash_tool", "system_tool", "file_tool", "git_tool"]
        elif "git" in tool_hint or "code" in tool_hint:
            preferred = ["bash_tool", "file_tool", "git_tool", "browser_tool"]
        else:
            preferred = ["bash_tool", "browser_tool", "computer_tool", "file_tool", "system_tool"]
        ordered = [name for name in preferred if name in self.tools]
        extras = [name for name in sorted(self.tools.keys()) if name not in ordered][:2]
        return "\n".join(f"- {name}" for name in ordered + extras)

    def _extract_quoted_text(self, text: str) -> str:
        for pattern in [r"'([^']+)'", r'"([^"]+)"', r"‘([^’]+)’", r"“([^”]+)”"]:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return ""

    def _fast_browser_action(self, step: dict) -> dict | None:
        text = f"{step.get('description', '')} {step.get('expected_result', '')}".lower()
        query = self._extract_quoted_text(step.get("description", "") or "") or self._extract_quoted_text(step.get("expected_result", "") or "")

        if any(word in text for word in ["navigate", "open", "নেভিগেট", "খুলো"]):
            for key, url in [
                ("google travel flights", "https://www.google.com/travel/flights"),
                ("travel flights", "https://www.google.com/travel/flights"),
                ("google travel", "https://www.google.com/travel/flights"),
                ("travel", "https://www.google.com/travel/flights"),
                ("youtube", "https://www.youtube.com"),
                ("daraz", "https://www.daraz.com.bd/"),
                ("chatgpt", "https://chatgpt.com"),
                ("google", "https://www.google.com"),
            ]:
                if key in text:
                    return {
                        "tool": "browser_tool",
                        "function": "navigate",
                        "params": {"url": url},
                        "expected_result": "Target site opens in the current browser session.",
                        "confidence": "high",
                        "reasoning": "Deterministic browser navigation fast-path.",
                    }

        if query and any(word in text for word in ["type", "টাইপ", "search box", "search bar", "সার্চ বক্স", "সার্চ বারে"]):
            return {
                "tool": "browser_tool",
                "function": "type_in",
                "params": {
                    "selector": "input#search|input[name='search_query']|input[placeholder*='Search']|input[type='search']|input[placeholder*='search']",
                    "text": query,
                },
                "expected_result": "The query is typed into the visible search input.",
                "confidence": "high",
                "reasoning": "Deterministic browser search-input fast-path.",
            }

        if any(word in text for word in ["search করো", "সার্চ করো", "search button", "সার্চ বাটন", "submit search"]):
            return {
                "tool": "browser_tool",
                "function": "press_key",
                "params": {"key": "Enter"},
                "expected_result": "The current search is submitted.",
                "confidence": "high",
                "reasoning": "Universal search submit via Enter is cheaper than LLM reasoning.",
            }

        result_index = self._extract_result_index(step)
        if result_index and any(word in text for word in ["result", "video", "play", "রেজাল্ট", "ভিডিও", "প্লে"]):
            selector = "a[href], ytd-video-renderer, div[data-qa-locator='product-item'], [role='link']"
            if any(word in text for word in ["youtube", "video", "ভিডিও", "প্লে"]):
                selector = "ytd-video-renderer, a#video-title, ytd-rich-item-renderer"
            return {
                "tool": "browser_tool",
                "function": "click_result_by_index",
                "params": {
                    "selector": selector,
                    "index": result_index,
                    "max_scrolls": 8,
                    "scroll_amount": 900,
                },
                "expected_result": f"Result #{result_index} is clicked after progressive scrolling if needed.",
                "confidence": "high",
                "reasoning": "Deterministic numbered-result fast-path.",
            }

        if (
            any(word in text for word in ["price", "product", "collect", "extract", "তালিকা", "দাম", "নাম", "product name"])
            and not any(word in text for word in ["sort", "filter", "select", "dropdown", "সাজাও", "সোর্ট", "ফিল্টার"])
        ):
            selector = "div[data-qa-locator='product-item'], [data-qa-locator='product-item'], a[href], [role='link']"
            if "youtube" in text or "video" in text:
                selector = "ytd-video-renderer, a[href], [role='link']"
            return {
                "tool": "browser_tool",
                "function": "progressive_collect",
                "params": {
                    "selector": selector,
                    "limit": 8,
                    "max_scrolls": 8,
                    "scroll_amount": 900,
                },
                "expected_result": "Visible matching result cards are collected while scrolling.",
                "confidence": "medium",
                "reasoning": "Deterministic browser extraction fast-path.",
            }
        return None

    async def _execute_step(self, step: dict, goal: str, similar_patterns: list = None,
                            task_id: str = "") -> dict:
        retries = 0
        similar_str = self._format_similar_patterns(similar_patterns or [])
        last_screen_hash = None
        stuck_count = 0

        while retries < self.MAX_RETRIES:
            if self._stop_requested:
                return {"success": False, "stopped": True}

            # 1. OBSERVE — স্ক্রিন দেখো (only for UI tools)
            tool_hint = step.get("tool_hint", "bash")
            is_browser_step = self._is_browser_step(step)
            needs_vision = (
                (self._settings().vision_enabled if self._settings() else config["features"].get("vision")) and
                (not VISION_ONLY_UI or any(t in tool_hint for t in ["computer", "browser"])) and
                not is_browser_step
            )

            screen_b64 = None
            screen_desc = "Screen check skipped (non-UI tool)"

            if is_browser_step:
                browser_observation = await self.tools["browser_tool"].execute("get_observation")
                if browser_observation.success and isinstance(browser_observation.output, dict):
                    observed = browser_observation.output
                    # URL update করো session_state তে
                    if observed.get("url"):
                        self.session_state.update_browser(
                            url=observed.get("url", ""),
                            title=observed.get("title", "")
                        )
                    # visible_text 600 chars পর্যন্ত — বেশি দিলে টোকেন নষ্ট
                    screen_desc = (
                        f"[BROWSER ACTIVE — browser_tool ব্যবহার করো, computer_tool.screenshot() নয়]\n"
                        f"URL={observed.get('url', '')} "
                        f"Title={observed.get('title', '')} "
                        f"Text={str(observed.get('visible_text', ''))[:600]}"
                    )
                else:
                    screen_desc = "[BROWSER ACTIVE — browser_tool ব্যবহার করো]\nBrowser observation unavailable"

            if needs_vision:
                screenshot_result = await self.tools["computer_tool"].execute("screenshot")
                screen_b64 = screenshot_result.output if screenshot_result.success else None

                if screen_b64:
                    # Stuck detection — compare screenshot hash
                    screen_hash = hash(screen_b64[:1000])  # quick hash of first chunk
                    if screen_hash == last_screen_hash:
                        stuck_count += 1
                        if stuck_count >= self.STUCK_THRESHOLD:
                            logger.warning(f"Stuck detected ({stuck_count}x same screen). Forcing different approach.")
                            step = {
                                **step,
                                "description": f"[STUCK RECOVERY] Alternative: {step.get('description', '')}",
                                "tool_hint": "bash" if tool_hint != "bash" else "computer"
                            }
                            stuck_count = 0
                    else:
                        stuck_count = 0
                    last_screen_hash = screen_hash

                    try:
                        screen_desc = await self.vision.describe(
                            screen_b64,
                            task_context=step.get("description", "")
                        )
                    except Exception as e:
                        logger.warning(f"Vision failed: {e}")
                        screen_desc = "Vision unavailable"

            # 2. THINK — action decide করো
            history_str = self.short_mem.to_context_string(3)  # 5→3: কম history = কম token
            action = self._fast_browser_action(step)
            if action is None:
                action = await self.reasoner.decide_action(
                    goal=goal,
                    step=step,
                    screen_state=screen_desc,
                    history=history_str,
                    similar_patterns=similar_str,
                    tool_catalog=self._tool_catalog_for_step(step),
                )
            action = self._maybe_upgrade_browser_action(step, action)

            logger.info(f"Action: {action.get('tool')}.{action.get('function')}()")
            self._emit(
                "thinking",
                task_id=task_id,
                text=f"{action.get('tool')}.{action.get('function')}() — {action.get('reasoning', '')[:140]}",
            )

            if self.overlay:
                self.overlay.update_thinking(
                    f"{action.get('tool')}.{action.get('function')}() — {action.get('reasoning', '')}"
                )
                self.overlay.add_log(
                    action.get('tool', ''),
                    action.get('function', ''),
                    action.get('reasoning', '')
                )
                self.overlay.update_cost(self.cost_tracker.live_status())

            # Safety check
            if await self._needs_confirmation(action):
                confirmed = await self._get_confirmation(action)
                if not confirmed:
                    await self._speak("বাদ দিলাম।")
                    return {"success": False, "skipped": True}

            # 3. ACT — execute করো with timing
            before_screenshot = screen_b64
            tool_name = action.get("tool", "computer_tool")
            function_name = action.get("function", "screenshot")
            params = action.get("params", {})
            await self._native_browser_guard(task_id, action)

            tool = self.tools.get(tool_name)
            if not tool:
                logger.error(f"Tool not found: {tool_name}")
                tool = self.tools.get("bash_tool")
                tool_name = "bash_tool"
                function_name = "run"
                params = {"command": f"echo 'Tool {tool_name} not found'"}

            start_time = time.time()
            self._emit(
                "tool",
                task_id=task_id,
                tool=tool_name,
                function=function_name,
                params=params,
                message="Tool execution started",
            )
            result = await tool.execute(function_name, **params)
            duration_ms = (time.time() - start_time) * 1000

            if result.success and self._step_requires_submit_after_typing(step, action):
                submit_start = time.time()
                submit = await self.tools["browser_tool"].execute("press_key", key="Enter")
                submit_duration_ms = (time.time() - submit_start) * 1000
                duration_ms += submit_duration_ms
                self._emit(
                    "tool",
                    task_id=task_id,
                    tool="browser_tool",
                    function="press_key",
                    params={"key": "Enter"},
                    success=submit.success,
                    duration_ms=submit_duration_ms,
                    error=submit.error,
                    output_preview="Pressed Enter after typing",
                    message="Implicit search submit after typing",
                )
                if submit.success:
                    if isinstance(result.output, dict):
                        result.output["submit_action"] = "Pressed Enter"
                else:
                    result = submit

            logger.debug(f"Tool result: success={result.success} error={result.error} ({duration_ms:.0f}ms)")
            if tool_name == "browser_tool":
                self._emit_browser_runtime(task_id, f"{tool_name}.{function_name}", result.output)

            # Session log
            self.session_log.log_action(
                tool=tool_name, function=function_name, params=params,
                success=result.success, error=result.error,
                duration_ms=duration_ms,
                cost_usd=self.cost_tracker.total_cost,
            )
            self._emit(
                "tool",
                task_id=task_id,
                tool=tool_name,
                function=function_name,
                params=params,
                success=result.success,
                duration_ms=duration_ms,
                error=result.error,
                output_preview=self._preview_output(result.output),
                message="Tool execution finished",
            )

            if result.output and not result.success:
                logger.warning(f"Tool error: {result.error}")
                self._emit("error", task_id=task_id, error=result.error or "Tool execution failed")

            # Wait for UI to update
            await asyncio.sleep(config["limits"]["screenshot_interval"])

            # 4. VERIFY — হয়েছে কিনা দেখো
            verified = {"success": result.success, "expected_met": result.success}
            semantic_verified = self._browser_semantic_verify(action, result.output)
            if semantic_verified:
                verified = semantic_verified

            if (
                result.success
                and self._step_requires_data(step)
                and self._action_is_non_extracting(action)
            ):
                tool_used = action.get("tool", "")
                fn_used = action.get("function", "")
                if tool_used == "computer_tool" and fn_used == "screenshot":
                    error_msg = "Browser data step-এ computer screenshot নিয়েছ — browser_tool.query_elements/extract_text/progressive_collect দিয়ে data extract করো।"
                else:
                    error_msg = "Step needs actual extracted data, but action only changed navigation/UI state."
                verified = {
                    "success": False,
                    "expected_met": False,
                    "error_detected": error_msg,
                }

            if result.success and action.get("tool") == "browser_tool" and isinstance(result.output, dict):
                if action.get("function") in {"query_elements", "progressive_collect"} and not (result.output.get("items") or result.output.get("extracted_items")):
                    verified = {
                        "success": False,
                        "expected_met": False,
                        "error_detected": "Browser extraction returned no items.",
                    }
                if action.get("function") == "click_result_by_index" and not (result.output.get("selected_result_index") or result.output.get("selected_index")):
                    verified = {
                        "success": False,
                        "expected_met": False,
                        "error_detected": "Numbered browser result click was not confirmed.",
                    }

            if (
                result.success
                and self._step_requires_target_interaction(step)
                and action.get("function") in {"reload", "scroll_page", "go_back", "go_forward", "wait_for_element", "wait_for_text"}
                and not (isinstance(result.output, dict) and (result.output.get("selected_result_index") or result.output.get("selected_index")))
            ):
                verified = {
                    "success": False,
                    "expected_met": False,
                    "error_detected": "Step requires clicking the requested numbered result, but the action did not confirm a target selection.",
                }

            # Visual verification — browser step-এ skip (semantic verify যথেষ্ট, screenshot বাড়তি token)
            if (result.success and before_screenshot and not semantic_verified and
                    tool_name in UI_TOOLS and tool_name != "browser_tool" and
                    action.get("expected_result") and
                    config["features"].get("vision")):
                try:
                    after_result = await self.tools["computer_tool"].execute("screenshot")
                    after_b64 = after_result.output if after_result.success else None
                    if after_b64:
                        vis_verified = await self.vision.verify_action(
                            before_screenshot,
                            after_b64,
                            action.get("expected_result", "")
                        )
                        verified = vis_verified
                except Exception as e:
                    logger.warning(f"Visual verify failed: {e}")

            # History-তে রাখো
            self.short_mem.add({
                "tool": tool_name,
                "function": function_name,
                "params": params,
                "success": verified.get("success", result.success),
                "error": result.error,
                "duration_ms": round(duration_ms, 1)
            })

            if verified.get("success") or verified.get("expected_met"):
                logger.info(f"Step succeeded ({duration_ms:.0f}ms)")
                browser_fields = self._browser_output_fields(result.output)

                # Session state: browser URL update
                if browser_fields.get("page_url"):
                    self.session_state.update_browser(
                        url=browser_fields["page_url"],
                        title=browser_fields.get("page_title", "")
                    )

                # Search results format করে UI-তে দেখাও
                items = browser_fields.get("extracted_items", [])
                page_text = ""
                page_url = browser_fields.get("page_url", "")
                if isinstance(result.output, dict):
                    page_text = result.output.get("text", "")
                formatted = self._format_search_results(
                    items,
                    title=step.get("description", "ফলাফল")[:50],
                    page_text=page_text,
                    page_url=page_url,
                )
                if formatted:
                    logger.info(f"\n{formatted}")
                    self._emit("step", task_id=task_id, text=formatted)

                return {
                    "success": True,
                    "action": action,
                    "result": str(result.output)[:200],
                    "duration_ms": duration_ms,
                    **browser_fields,
                }

            else:
                # 5. REPLAN
                retries += 1
                error_info = verified.get("error_detected") or result.error or "Unknown error"
                smart_fallback = await self._smart_browser_fallback(step, action, str(error_info))
                if smart_fallback:
                    logger.info("Smart browser fallback succeeded after browser selector failure")
                    return smart_fallback
                logger.warning(f"Attempt {retries}/{self.MAX_RETRIES} failed: {error_info}")
                self._emit(
                    "browser",
                    task_id=task_id,
                    browser_mode="native" if tool_name == "browser_tool" else None,
                    progress="retrying",
                    visible_action="retrying after native failure" if tool_name == "browser_tool" else None,
                    browser_engine_in_use="native" if tool_name == "browser_tool" else None,
                    browser_retry_reason=str(error_info)[:240],
                )
                await self._speak(f"আবার চেষ্টা করছি... ({retries}/{self.MAX_RETRIES})")

                self.session_log.log_event("replan", {
                    "retry": retries, "error": str(error_info)[:200]
                })

                if self.overlay:
                    self.overlay.update_thinking(f"Replanning... ({retries}/{self.MAX_RETRIES})")
                self._emit(
                    "thinking",
                    task_id=task_id,
                    text=f"Replanning... ({retries}/{self.MAX_RETRIES})",
                )

                error_class = ""
                browser_tool = self.tools.get("browser_tool")
                if browser_tool and hasattr(browser_tool, "_last_error_class"):
                    error_class = browser_tool._last_error_class
                enhanced_error = f"[{error_class.upper()}] {error_info}" if error_class and error_class != "unknown" else str(error_info)
                step = await self.reasoner.replan(
                    original_step=step,
                    error=enhanced_error,
                    context=history_str
                )

        return {"success": False, "error": f"Failed after {self.MAX_RETRIES} retries"}
