from __future__ import annotations

import os
import uuid
from typing import Any, Callable, Optional

import yaml

from agent.executor import Executor
from tools.claw_commands import ClawCommandsTool
from agent.memory_manager import MemoryManager
from agent.planner import Planner
from agent.task_manager import TaskManager
from agent.tool_registry import ToolRegistry
from core.loop import NOVALoop
from core.reasoner import Reasoner
from runtime.browser_runtime import BrowserRuntimeManager, normalize_browser_name
from tools.bash import BashTool
from tools.browser import BrowserTool
from tools.computer import ComputerTool
from tools.file import FileTool
from tools.git import GitTool
from tools.reveng import ReverseEngineerTool
from tools.system import SystemTool
from tracking.cost import CostTracker


class NovaAgent:
    """Production-style autonomous agent core built on top of existing NOVA runtime pieces."""

    def __init__(self, *, tts=None, overlay=None, event_handler: Optional[Callable] = None,
                 settings_provider: Optional[Callable] = None):
        config = yaml.safe_load(open("config.yaml", "r", encoding="utf-8"))
        self.settings_provider = settings_provider
        self.memory = MemoryManager()
        self.cost_tracker = CostTracker(limit_usd=config["limits"]["session_cost_limit_usd"])
        self.reasoner = Reasoner(self.cost_tracker)
        default_browser = settings_provider().preferred_browser if settings_provider else config.get("browser", {}).get("default_browser", "chromium")
        self.browser_runtime = BrowserRuntimeManager(default_browser=default_browser)
        self.tool_registry = ToolRegistry(self._build_tools(settings_provider))
        self.planner = Planner(self.reasoner, self.tool_registry)
        self.task_manager = TaskManager()
        self.loop = NOVALoop(
            tts=tts,
            overlay=overlay,
            event_handler=event_handler,
            settings_provider=settings_provider,
            cost_tracker=self.cost_tracker,
            reasoner=self.reasoner,
            short_mem=self.memory.short_term,
            long_mem=self.memory.long_term,
            checkpoints=self.memory.checkpoints,
            journal=self.memory.journal,
            tools=self.tool_registry.all(),
        )
        self.executor = Executor(self.loop, self.memory, self.task_manager)

    def _build_tools(self, settings_provider: Optional[Callable]) -> dict[str, Any]:
        browser_headless = settings_provider().browser_headless if settings_provider else None
        preferred_browser = settings_provider().preferred_browser if settings_provider else "chromium"
        tools = {
            "computer_tool": ComputerTool(),
            "bash_tool": BashTool(),
            "browser_tool": BrowserTool(
                headless_override=browser_headless,
                browser_preference=preferred_browser,
                runtime_manager=self.browser_runtime,
            ),
            "file_tool": FileTool(),
            "system_tool": SystemTool(),
            "git_tool": GitTool(),
            "reveng_tool": ReverseEngineerTool(),
        }

        if config := yaml.safe_load(open("config.yaml", "r", encoding="utf-8")):
            if config.get("features", {}).get("smart_browser"):
                try:
                    from tools.smart_browser import SmartBrowserTool
                    tools["smart_browser_tool"] = SmartBrowserTool(
                        browser_preference=preferred_browser,
                        runtime_manager=self.browser_runtime,
                    )
                except ImportError:
                    pass
        self.browser_runtime.bind_tools(
            browser_tool=tools.get("browser_tool"),
            smart_browser_tool=tools.get("smart_browser_tool"),
        )
        return tools

    @property
    def tools(self) -> dict[str, Any]:
        return self.tool_registry.all()

    async def run_goal(self, goal: str, *, task_id: str, mode: str, conversation_context: str = "",
                       browser_mode: str | None = None, requested_browser: str | None = None,
                       task_policy: str | None = None) -> dict[str, Any]:
        if task_policy in {"brain_answer", "brain_then_headless"}:
            return await self._run_answer_policy(
                goal,
                task_id=task_id,
                mode=mode,
                conversation_context=conversation_context,
                task_policy=task_policy,
            )
        if task_policy in {"headless_info_search", "headless_product_search"}:
            return await self._run_headless_policy(
                goal,
                task_id=task_id,
                mode=mode,
                task_policy=task_policy,
            )
        if browser_mode:
            await self._preflight_browser(
                task_id=task_id,
                owner="browser_tool",
                requested_browser=requested_browser,
                browser_mode=browser_mode,
            )
        if browser_mode == "browser_semantic_assist" and "smart_browser_tool" in self.tools:
            result = await self.loop.run_browser_goal_with_smart_agent(
                goal,
                task_id=task_id,
                mode=mode,
                conversation_context=conversation_context,
            )
            if result.get("success"):
                result["browser_mode"] = browser_mode
                result.update(self.browser_runtime.get_state())
                self.browser_runtime.restore_default_browser()
                self._apply_browser_defaults()
                return result
        if browser_mode in {"hybrid", "native_first", "native"} and self.loop.event_handler:
            try:
                self.loop.event_handler("thinking", {
                    "task_id": task_id,
                    "text": "Native browser execution selected. browser-use will be used only if recovery is needed.",
                })
            except Exception:
                pass
        similar_patterns = await self.memory.find_similar_patterns(goal)
        plan = await self.planner.create_plan(
            goal,
            execution_mode=mode,
            conversation_context=self.memory.build_context(task_id, conversation_context),
            similar_patterns=similar_patterns,
        )
        result = await self.executor.run_plan(
            task_id=task_id,
            goal=goal,
            mode=mode,
            plan=plan,
            conversation_context=conversation_context,
        )
        reflection = await self.planner.reflect(goal, plan, result)
        self.task_manager.finish(task_id, result.get("summary", ""), reflection, bool(result.get("success")))
        result["plan"] = plan
        result["reflection"] = reflection
        result["task_policy"] = task_policy or ("visible_browser_task" if browser_mode else ("code_dev_task" if mode == "code" else "tool"))
        result["answer_source"] = "visible_browser" if browser_mode else "tool"
        result["headless_used"] = False
        result["web_verification_used"] = False
        result["browser_mode"] = "native" if browser_mode in {"browser_use_first", "hybrid", "native_first"} else (browser_mode or "")
        result.update(self.browser_runtime.get_state())
        if browser_mode:
            self.browser_runtime.restore_default_browser()
            self._apply_browser_defaults()
        return result

    async def _run_answer_policy(self, goal: str, *, task_id: str, mode: str,
                                 conversation_context: str, task_policy: str) -> dict[str, Any]:
        answer = await self.reasoner.answer_question(goal, conversation_context=conversation_context)
        use_web = task_policy == "brain_then_headless" and (
            answer.get("needs_web") or answer.get("confidence") in {"low", "medium"}
        )
        if use_web:
            web_result = await self._run_headless_policy(
                goal,
                task_id=task_id,
                mode=mode,
                task_policy="headless_info_search",
            )
            web_result["task_policy"] = task_policy
            web_result["answer_source"] = "mixed"
            web_result["web_verification_used"] = True
            return web_result
        summary = answer.get("answer") or "No answer generated."
        return {
            "task_id": task_id,
            "goal": goal,
            "mode": mode,
            "steps_completed": 1,
            "step_stats": {"total": 1, "passed": 1, "failed": 0},
            "success": True,
            "cost": self.cost_tracker.report(),
            "summary": summary,
            "result": answer,
            "task_policy": task_policy,
            "answer_source": "llm",
            "headless_used": False,
            "web_verification_used": False,
        }

    async def _run_headless_policy(self, goal: str, *, task_id: str, mode: str, task_policy: str) -> dict[str, Any]:
        browser_tool = self.tools["browser_tool"]
        site_hint = ""
        lowered = goal.lower()
        for token in ["daraz", "youtube", "amazon", "wikipedia", "google"]:
            if token in lowered:
                site_hint = token
                break
        query = goal
        result = await browser_tool.execute(
            "headless_task",
            query=query,
            site_hint=site_hint,
            mode="product" if task_policy == "headless_product_search" else "info",
        )
        output = result.output if isinstance(result.output, dict) else {}
        summary = output.get("text") or output.get("summary") or (
            f"Found {output.get('result_count', 0)} results."
        )
        if output.get("items"):
            preview = []
            for item in output.get("items", [])[:3]:
                title = item.get("title") or item.get("text", "")[:80]
                price = item.get("price", "")
                preview.append(f"{title}{f' — {price}' if price else ''}")
            summary = "\n".join(preview)
        return {
            "task_id": task_id,
            "goal": goal,
            "mode": mode,
            "steps_completed": 1,
            "step_stats": {"total": 1, "passed": 1 if result.success else 0, "failed": 0 if result.success else 1},
            "success": result.success,
            "error": result.error,
            "cost": self.cost_tracker.report(),
            "summary": summary if result.success else (result.error or "Headless fetch failed"),
            "result": output,
            "page_url": output.get("page_url", ""),
            "page_title": output.get("page_title", ""),
            "extracted_items": output.get("items") or output.get("extracted_items", []),
            "price_summary": output.get("price_summary", ""),
            "task_policy": task_policy,
            "answer_source": "headless_web",
            "headless_used": True,
            "web_verification_used": True,
            "browser_mode": "headless",
            "browser_engine_in_use": "headless_web",
        }

    def _apply_browser_defaults(self) -> None:
        default_browser = self.browser_runtime.default_browser
        browser_tool = self.tools.get("browser_tool")
        smart_browser_tool = self.tools.get("smart_browser_tool")
        if browser_tool and hasattr(browser_tool, "set_browser_preference"):
            browser_tool.set_browser_preference(default_browser)
        if smart_browser_tool and hasattr(smart_browser_tool, "set_browser_preference"):
            smart_browser_tool.set_browser_preference(default_browser)

    async def _preflight_browser(self, *, task_id: str, owner: str, requested_browser: str | None,
                                 browser_mode: str) -> dict[str, Any]:
        if self.settings_provider:
            settings = self.settings_provider()
            self.browser_runtime.set_default_browser(normalize_browser_name(settings.preferred_browser))
        result = await self.browser_runtime.prepare_for(
            owner=owner,
            requested_browser=requested_browser,
            computer_tool=self.tools["computer_tool"],
        )
        if self.loop.event_handler:
            try:
                self.loop.event_handler("browser", {
                    "task_id": task_id,
                    "browser_mode": browser_mode,
                    "progress": "preflight",
                    "default_browser": result.default_browser,
                    "requested_browser": result.requested_browser,
                    "active_browser": result.active_browser,
                    "browser_preflight": result.browser_preflight,
                    "browser_reused": result.browser_reused,
                    "active_browser_source": result.active_browser_source,
                    "visible_action": result.browser_preflight,
                    "results_collected": 0,
                    "browser_engine_in_use": "native",
                    "browser_session_ready": owner == "browser_tool",
                    "browser_use_ready": False,
                })
            except Exception:
                pass
        return result.to_dict()

    async def run_direct_command(self, command: str, *, task_id: str, mode: str) -> dict[str, Any]:
        result = await self.executor.run_direct_command(task_id=task_id, command=command, mode=mode)
        reflection = {
            "success": bool(result.get("success")),
            "completed_steps": 1,
            "total_steps": 1,
            "next_step": "",
            "notes": result.get("summary", ""),
        }
        self.task_manager.finish(task_id, result.get("summary", ""), reflection, bool(result.get("success")))
        result["reflection"] = reflection
        return result

    async def health_check(self) -> dict[str, Any]:
        results = {}

        r = await self.tools["bash_tool"].execute("run", command="echo nova_health_ok")
        results["bash"] = r.success and "nova_health_ok" in str(r.output)

        tmp = f"/tmp/nova_health_{uuid.uuid4().hex}.txt"
        r = await self.tools["file_tool"].execute("write", path=tmp, content="health")
        r2 = await self.tools["file_tool"].execute("read", path=tmp)
        await self.tools["file_tool"].execute("delete", path=tmp)
        results["file"] = r.success and r2.success and r2.output == "health"

        r = await self.tools["system_tool"].execute("get_system_info")
        results["system"] = r.success and bool(r.output.get("os"))

        results["git"] = True
        r = await self.tools["reveng_tool"].execute("compute_hash", path="/bin/ls")
        results["reveng"] = r.success

        if os.environ.get("DISPLAY"):
            r = await self.tools["computer_tool"].execute("screenshot")
            results["computer"] = r.success
        else:
            results["computer"] = None

        try:
            import playwright  # noqa: F401

            results["browser"] = True
        except ImportError:
            results["browser"] = None

        return results

    async def shutdown(self) -> None:
        browser_tool = self.tools.get("browser_tool")
        if browser_tool and hasattr(browser_tool, "close"):
            try:
                await browser_tool.close()
            except Exception:
                pass
        smart_browser_tool = self.tools.get("smart_browser_tool")
        if smart_browser_tool and hasattr(smart_browser_tool, "close"):
            try:
                await smart_browser_tool.close()
            except Exception:
                pass
        self.browser_runtime.restore_default_browser()

    def request_stop(self) -> None:
        self.executor.request_stop()
