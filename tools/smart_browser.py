"""
NOVA Smart Browser Tool
browser-use library integration — natural language web automation
Wraps browser-use Agent for complex web tasks with visual element detection
"""
import asyncio
import os
from typing import Callable, Optional
import httpx
import yaml
from loguru import logger
from runtime.browser_runtime import normalize_browser_name
from runtime.browser_use_support import prepare_browser_use_bundle
from tools.base import BaseTool, ToolResult


class SmartBrowserTool(BaseTool):
    """
    browser-use Agent wrapper.
    Use this for complex web tasks that need natural language understanding:
    - Filling complex forms
    - Multi-step web workflows
    - Finding elements by visual description
    - Extracting structured data from pages

    For simple navigation use browser_tool instead.
    """
    name = "smart_browser_tool"

    def __init__(self, browser_preference: str = "chromium", runtime_manager=None):
        self._agent = None
        self._api_key = os.getenv("OPENROUTER_API_KEY", "")
        self._config = yaml.safe_load(open("config.yaml", "r", encoding="utf-8"))
        self._bundle_path = prepare_browser_use_bundle()
        self._browser_session = None
        self._event_callback: Optional[Callable[[str, dict], None]] = None
        self._last_history = None
        self._browser_preference = normalize_browser_name(browser_preference)
        self._actual_browser = self._browser_preference
        self._runtime_manager = runtime_manager
        self._active_signature: str | None = None
        self._browser_agent_model = self._config.get("models", {}).get("browser_agent", "ollama:phi3")

    def _is_local_model(self, model: str) -> bool:
        return str(model).startswith("ollama:")

    def _local_browser_model_ready(self) -> bool:
        if not self._is_local_model(self._browser_agent_model):
            return False
        try:
            base = self._config.get("ollama", {}).get("base_url", "http://127.0.0.1:11434").rstrip("/")
            model = self._browser_agent_model.split(":", 1)[1]
            with httpx.Client(timeout=5) as client:
                resp = client.post(f"{base}/api/show", json={"name": model})
                return resp.status_code == 200
        except Exception:
            return False

    def _build_llm(self):
        from browser_use import ChatOpenAI

        model = self._browser_agent_model
        if self._is_local_model(model) and self._local_browser_model_ready():
            local_name = model.split(":", 1)[1]
            compat_url = self._config.get("ollama", {}).get("openai_compat_url", "http://127.0.0.1:11434/v1")
            return ChatOpenAI(
                model=local_name,
                api_key="ollama",
                base_url=compat_url,
                temperature=0,
                max_completion_tokens=1200,
            )
        remote_model = self._config.get("ollama", {}).get("fallback_openrouter_model", "google/gemini-2.5-flash")
        return ChatOpenAI(
            model=remote_model if self._is_local_model(model) else model,
            api_key=self._api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=0,
            max_completion_tokens=2000,
            default_headers={
                "HTTP-Referer": "https://nova-agent.local",
                "X-Title": "NOVA Agent"
            }
        )

    def set_event_callback(self, callback: Optional[Callable[[str, dict], None]]) -> None:
        self._event_callback = callback

    def _emit(self, progress: str, **payload) -> None:
        if self._event_callback:
            try:
                self._event_callback("browser", {"progress": progress, **payload})
            except Exception:
                pass

    async def _ensure_session(self):
        signature = self._browser_preference
        if self._browser_session is not None and self._active_signature != signature:
            await self.close()
        if self._browser_session is not None:
            return self._browser_session
        from browser_use import BrowserProfile, BrowserSession
        launch_kwargs = self._profile_kwargs(self._browser_preference)
        profile = BrowserProfile(
            headless=False,
            highlight_elements=True,
            window_size={"width": 1366, "height": 900},
            minimum_wait_page_load_time=0.5,
            wait_between_actions=0.35,
            **launch_kwargs,
        )
        self._browser_session = BrowserSession(browser_profile=profile)
        self._active_signature = signature
        self._actual_browser = self._browser_preference
        return self._browser_session

    async def _preflight_session(self) -> dict:
        session = await self._ensure_session()
        diagnostics = {
            "attempted": True,
            "session_ready": False,
            "browser_state_available": False,
            "page_url": "",
            "page_title": "",
        }
        try:
            if hasattr(session, "start"):
                await session.start()
            diagnostics["session_ready"] = True
            page = None
            if hasattr(session, "get_current_page"):
                page = await session.get_current_page()
            if page and hasattr(page, "bring_to_front"):
                await page.bring_to_front()
            state = None
            if hasattr(session, "get_browser_state_summary"):
                state = await asyncio.wait_for(session.get_browser_state_summary(), timeout=12)
            if state is not None:
                diagnostics["browser_state_available"] = True
                diagnostics["page_url"] = str(getattr(state, "url", "") or "")
                diagnostics["page_title"] = str(getattr(state, "title", "") or "")
            elif page is not None:
                diagnostics["browser_state_available"] = True
                diagnostics["page_url"] = str(getattr(page, "url", "") or "")
                if hasattr(page, "title"):
                    diagnostics["page_title"] = str(await page.title() or "")
        except Exception as exc:
            diagnostics["error"] = str(exc)
            logger.warning(f"Smart browser preflight failed: {exc}")
        if self._runtime_manager:
            self._runtime_manager.set_diagnostics(
                browser_engine_in_use="browser-use",
                browser_session_ready=diagnostics["session_ready"],
                browser_use_ready=diagnostics["browser_state_available"],
                browser_retry_reason=diagnostics.get("error", ""),
            )
        return diagnostics

    def _profile_kwargs(self, browser: str) -> dict:
        browser = normalize_browser_name(browser)
        if browser == "chrome":
            return {"channel": "chrome"}
        if browser == "edge":
            return {"channel": "msedge"}
        if browser == "firefox":
            return {"channel": "firefox"}
        return {}

    def set_browser_preference(self, value: str) -> None:
        self._browser_preference = normalize_browser_name(value)

    def has_live_session(self) -> bool:
        return self._browser_session is not None

    def matches_browser(self, browser: str) -> bool:
        candidate = normalize_browser_name(browser)
        return candidate in {normalize_browser_name(self._browser_preference), normalize_browser_name(self._actual_browser)}

    async def focus_live_session(self) -> None:
        if self._browser_session is None or not hasattr(self._browser_session, "get_current_page"):
            return
        try:
            page = await self._browser_session.get_current_page()
            if page and hasattr(page, "bring_to_front"):
                await page.bring_to_front()
        except Exception:
            pass

    def _extract_history_summary(self, history) -> dict:
        final_result = ""
        extracted_items = []
        page_url = ""
        page_title = ""
        selected_result_index = None
        try:
            if hasattr(history, "final_result"):
                final_result = str(history.final_result() or "").strip()
        except Exception:
            final_result = ""
        try:
            if hasattr(history, "extracted_content"):
                extracted = history.extracted_content()
                if isinstance(extracted, list):
                    extracted_items = [str(item)[:240] for item in extracted[:8] if item]
                elif extracted:
                    extracted_items = [str(extracted)[:240]]
        except Exception:
            extracted_items = []
        try:
            if hasattr(history, "urls"):
                urls = history.urls()
                if urls:
                    page_url = str(urls[-1])
        except Exception:
            page_url = ""
        try:
            if hasattr(history, "action_names"):
                actions = history.action_names()
                for idx, name in enumerate(actions, start=1):
                    lower = str(name).lower()
                    if "click" in lower and ("3" in lower or "third" in lower):
                        selected_result_index = idx
                        break
        except Exception:
            selected_result_index = None

        summary = {
            "attempted": True,
            "session_ready": True,
            "browser_state_available": True,
            "recovery_used": False,
            "page_url": page_url,
            "page_title": page_title,
            "extracted_items": extracted_items,
            "selected_result_index": selected_result_index,
            "active_browser": self._actual_browser,
            "summary": final_result or (extracted_items[0] if extracted_items else str(history)[:500]),
        }
        text = str(history)
        if (not summary["page_url"]) and ("https://" in text or "http://" in text):
            for token in text.split():
                if token.startswith("http://") or token.startswith("https://"):
                    summary["page_url"] = token.strip("',)")
                    break
        return summary

    async def run_web_task(self, task: str) -> ToolResult:
        """
        Natural language web task দাও — browser-use Agent execute করবে

        Example tasks:
        - "Go to youtube.com and search for 'lofi music'"
        - "Find the login form and fill it with username='test' password='test'"
        - "Extract all product prices from this page"
        """
        try:
            from browser_use import Agent

            llm = self._build_llm()

            preflight = await self._preflight_session()
            if not preflight.get("session_ready") or not preflight.get("browser_state_available"):
                self._emit(
                    "browser-use skipped: session not ready",
                    browser_mode="browser_semantic_assist",
                    active_browser=self._actual_browser,
                    visible_action="preflight failed",
                    results_collected=0,
                    browser_engine_in_use="browser-use",
                    browser_session_ready=bool(preflight.get("session_ready")),
                    browser_use_ready=bool(preflight.get("browser_state_available")),
                    browser_retry_reason=preflight.get("error", "browser-use preflight failed"),
                )
                return ToolResult(
                    success=False,
                    error=preflight.get("error", "browser-use preflight failed"),
                    output={
                        "attempted": True,
                        "session_ready": bool(preflight.get("session_ready")),
                        "browser_state_available": bool(preflight.get("browser_state_available")),
                        "page_url": preflight.get("page_url", ""),
                        "page_title": preflight.get("page_title", ""),
                        "summary": "browser-use skipped because session preflight failed",
                        "extracted_items": [],
                        "recovery_used": False,
                    },
                )
            browser_session = await self._ensure_session()

            async def step_callback(browser_state, agent_output, step_number):
                page = getattr(browser_state, "page_summary", None)
                summary = str(page or browser_state)[:240]
                self._emit(
                    "browser-use running",
                    browser_mode="browser_semantic_assist",
                    active_browser=self._actual_browser,
                    visible_action=f"step {step_number}",
                    results_collected=0,
                    message=summary,
                    browser_engine_in_use="browser-use",
                    browser_session_ready=True,
                    browser_use_ready=True,
                )

            stable_task = (
                "You are NOVA browser operator. Work slowly and verify each page transition. "
                "Prefer existing visible elements, dismiss popups only when needed, avoid random retries, "
                "and only finish when the requested browser outcome is actually visible.\n\n"
                f"Task: {task}"
            )
            agent = Agent(
                task=stable_task,
                llm=llm,
                browser_session=browser_session,
                register_new_step_callback=step_callback,
                max_actions_per_step=5,
                use_vision=not (self._is_local_model(self._browser_agent_model) and self._local_browser_model_ready()),
                llm_timeout=60,
                step_timeout=90,
            )
            self._emit(
                "browser-use started",
                browser_mode="browser_semantic_assist",
                active_browser=self._actual_browser,
                visible_action="planning",
                browser_engine_in_use="browser-use",
                browser_session_ready=True,
                browser_use_ready=True,
            )
            result = await asyncio.wait_for(agent.run(), timeout=150)
            self._last_history = result

            if result:
                summary = self._extract_history_summary(result)
                if self._runtime_manager:
                    self._runtime_manager.set_diagnostics(
                        browser_engine_in_use="browser-use",
                        browser_session_ready=True,
                        browser_use_ready=True,
                        browser_retry_reason="",
                    )
                self._emit(
                    "browser-use completed",
                    browser_mode="browser_semantic_assist",
                    active_browser=self._actual_browser,
                    visible_action="done",
                    browser_engine_in_use="browser-use",
                    browser_session_ready=True,
                    browser_use_ready=True,
                )
                return ToolResult(success=True, output=summary)
            return ToolResult(success=False, error="Agent returned no result")

        except ImportError as e:
            return ToolResult(success=False,
                              error=f"browser-use not available: {e}. Local bundle: {bool(self._bundle_path)}")
        except asyncio.TimeoutError:
            logger.error("SmartBrowser task timed out")
            if self._runtime_manager:
                self._runtime_manager.set_diagnostics(
                    browser_engine_in_use="browser-use",
                    browser_session_ready=True,
                    browser_use_ready=False,
                    browser_retry_reason="browser-use task timed out",
                )
            self._emit(
                "browser-use timed out",
                browser_mode="browser_semantic_assist",
                active_browser=self._actual_browser,
                visible_action="timed out",
                browser_engine_in_use="browser-use",
                browser_session_ready=True,
                browser_use_ready=False,
                browser_retry_reason="browser-use task timed out",
            )
            return ToolResult(
                success=False,
                error="browser-use task timed out",
                output={
                    "attempted": True,
                    "session_ready": True,
                    "browser_state_available": False,
                    "page_url": "",
                    "page_title": "",
                    "summary": "browser-use timed out",
                    "extracted_items": [],
                    "recovery_used": False,
                },
            )
        except Exception as e:
            logger.error(f"SmartBrowser task failed: {e}")
            if self._runtime_manager:
                self._runtime_manager.set_diagnostics(
                    browser_engine_in_use="browser-use",
                    browser_session_ready=True,
                    browser_use_ready=False,
                    browser_retry_reason=str(e),
                )
            return ToolResult(
                success=False,
                error=str(e),
                output={
                    "attempted": True,
                    "session_ready": True,
                    "browser_state_available": False,
                    "page_url": "",
                    "page_title": "",
                    "summary": str(e),
                    "extracted_items": [],
                    "recovery_used": False,
                },
            )

    async def close(self) -> ToolResult:
        try:
            if self._browser_session is not None:
                if hasattr(self._browser_session, "stop"):
                    await self._browser_session.stop()
                elif hasattr(self._browser_session, "close"):
                    await self._browser_session.close()
                if hasattr(self._browser_session, "kill"):
                    await self._browser_session.kill()
            self._browser_session = None
            self._agent = None
            self._active_signature = None
            if self._runtime_manager:
                self._runtime_manager.set_diagnostics(
                    browser_engine_in_use="native",
                    browser_session_ready=False,
                    browser_use_ready=False,
                    browser_retry_reason="",
                )
            return ToolResult(success=True, output="Smart browser session closed")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def extract_data(self, url: str, description: str) -> ToolResult:
        """
        Page থেকে structured data extract করো

        url: যে page থেকে data নেবে
        description: কী data দরকার — e.g. "Extract all article titles and links"
        """
        task = f"Go to {url} and {description}. Return the data as structured text."
        return await self.run_web_task(task)

    async def fill_form(self, url: str, form_description: str, data: dict) -> ToolResult:
        """
        Form fill করো

        url: form-এর page
        form_description: form-টা কী
        data: field values dict
        """
        data_str = ", ".join(f"{k}='{v}'" for k, v in data.items())
        task = f"Go to {url}. Find the {form_description} form. Fill it with: {data_str}. Submit the form."
        return await self.run_web_task(task)

    async def search_and_get(self, site: str, query: str) -> ToolResult:
        """
        Site-এ search করো এবং results পাও

        site: e.g. "youtube.com", "google.com"
        query: search query
        """
        task = f"Go to {site}, search for '{query}', and return the top results with titles and URLs."
        return await self.run_web_task(task)
