from __future__ import annotations

from dataclasses import dataclass
import re


SHELL_PREFIXES = (
    "echo ",
    "pwd",
    "ls",
    "find ",
    "mkdir ",
    "touch ",
    "cat ",
    "cp ",
    "mv ",
    "grep ",
    "python ",
    "python3 ",
    "pip ",
    "git ",
    "npm ",
    "node ",
    "curl ",
    "wget ",
    "sed ",
    "awk ",
    "tar ",
    "zip ",
    "unzip ",
    "which ",
    "sleep ",
    "ps ",
    "kill ",
)


@dataclass
class OrchestrationDecision:
    mode: str
    goal: str
    summary: str
    task_policy: str | None = None
    direct_command: str | None = None
    browser_mode: str | None = None
    requested_browser: str | None = None


class TaskOrchestrator:
    BROWSER_KEYWORDS = {
        "chrome": "chrome",
        "google chrome": "chrome",
        "chromium": "chromium",
        "firefox": "firefox",
        "edge": "edge",
        "microsoft edge": "edge",
        "brave": "brave",
        "webkit": "webkit",
    }

    COMPLEX_BROWSER_KEYWORDS = (
        "search", "scroll", "play", "result", "login", "form", "flight", "date", "picker",
        "return", "checkout", "product", "price", "extract", "find", "youtube", "daraz",
        "খুঁজ", "সার্চ", "স্ক্রল", "রেজাল্ট", "লগইন", "ফর্ম", "তারিখ", "দাম", "প্লে",
    )
    REVENG_BROWSER_KEYWORDS = ("network", "api", "xhr", "reverse engineer", "capture", "traffic", "endpoint")
    PRODUCT_CHECK_KEYWORDS = (
        "product", "price", "lowest", "compare", "availability", "stock", "check", "shop",
        "প্রডাক্ট", "দাম", "কম দাম", "সবচেয়ে কম", "চেক", "তুলনা", "স্টক", "কিনতে",
    )
    VISIBLE_BROWSER_KEYWORDS = (
        "open", "play", "click", "login", "form", "watch", "browse", "scroll",
        "খুলো", "প্লে", "ক্লিক", "লগইন", "ফর্ম", "স্ক্রল",
    )
    INFO_FRESHNESS_KEYWORDS = (
        "latest", "today", "current", "recent", "now", "price", "weather", "news",
        "আজ", "এখন", "বর্তমান", "সর্বশেষ", "দাম", "খবর",
    )
    INFO_QUESTION_HINTS = (
        "what", "why", "how", "explain", "summarize", "define", "tell me",
        "কি", "কী", "কেন", "কিভাবে", "ব্যাখ্যা", "বল", "মানে",
    )

    def classify(self, text: str) -> OrchestrationDecision:
        goal = text.strip()
        lowered = goal.lower()
        requested_browser = self.extract_browser_preference(goal)

        if self._is_direct_command(goal):
            return OrchestrationDecision(
                mode="direct_command",
                goal=goal,
                summary="Direct shell execution selected",
                task_policy="tool_direct",
                direct_command=goal,
            )

        if any(word in lowered for word in self.REVENG_BROWSER_KEYWORDS):
            return OrchestrationDecision(
                mode="browser_reveng",
                goal=goal,
                summary="Browser reverse engineering mode selected",
                task_policy="reveng_task",
                browser_mode="native",
                requested_browser=requested_browser,
            )

        if self._is_product_check(goal):
            return OrchestrationDecision(
                mode="headless_product_search",
                goal=goal,
                summary="Headless product/site-check mode selected",
                task_policy="headless_product_search",
                browser_mode="headless",
                requested_browser=requested_browser,
            )

        if any(word in lowered for word in ["browser", "website", "open url", "http://", "https://", "youtube", "daraz", "google", "site", "page", "web"]):
            browser_mode = "hybrid" if any(word in lowered for word in self.COMPLEX_BROWSER_KEYWORDS) else "native"
            return OrchestrationDecision(
                mode="visible_browser_task" if browser_mode == "hybrid" else "simple_browser_native",
                goal=goal,
                summary="Browser mode selected",
                task_policy="visible_browser_task",
                browser_mode=browser_mode,
                requested_browser=requested_browser,
            )

        if any(word in lowered for word in ["screen", "click", "type", "window", "ui", "desktop"]):
            return OrchestrationDecision(
                mode="ui_automation",
                goal=goal,
                summary="Desktop automation mode selected",
                task_policy="desktop_automation_task",
            )

        if any(word in lowered for word in ["code", "repo", "project", "bug", "fix", "test", ".py", "file"]):
            return OrchestrationDecision(
                mode="code",
                goal=goal,
                summary="Project/code mode selected",
                task_policy="code_dev_task",
            )

        if (
            goal.endswith("?")
            or re.match(r"^(what|why|how|explain|summarize|define)\b", lowered)
            or any(token in lowered for token in self.INFO_QUESTION_HINTS)
        ):
            policy = "brain_then_headless" if any(word in lowered for word in self.INFO_FRESHNESS_KEYWORDS) else "brain_answer"
            return OrchestrationDecision(
                mode="conversation",
                goal=goal,
                summary="Conversational mode selected",
                task_policy=policy,
            )

        return OrchestrationDecision(
            mode="agent",
            goal=goal,
            summary="General autonomous mode selected",
            task_policy="visible_browser_task" if any(word in lowered for word in self.COMPLEX_BROWSER_KEYWORDS) else "brain_then_headless",
            browser_mode="hybrid" if any(word in lowered for word in self.COMPLEX_BROWSER_KEYWORDS) else None,
            requested_browser=requested_browser,
        )

    def extract_browser_preference(self, text: str) -> str | None:
        lowered = text.lower()
        for key, value in sorted(self.BROWSER_KEYWORDS.items(), key=lambda item: len(item[0]), reverse=True):
            if key in lowered:
                return value
        return None

    def _is_direct_command(self, goal: str) -> bool:
        stripped = goal.strip()
        lowered = stripped.lower()
        if stripped.startswith("!"):
            return True
        if stripped.startswith("```") and stripped.endswith("```"):
            return True
        first_token = stripped.split(maxsplit=1)[0] if stripped else ""
        looks_like_sentence = (
            stripped[:1].isupper()
            and (" " in stripped)
            and not any(ch in stripped for ch in ["|", "&&", ";", "~/", "/"])
        )
        if looks_like_sentence:
            return False
        return first_token == first_token.lower() and any(lowered.startswith(prefix) for prefix in SHELL_PREFIXES)

    def _is_product_check(self, goal: str) -> bool:
        lowered = goal.lower()
        if not any(word in lowered for word in self.PRODUCT_CHECK_KEYWORDS):
            return False
        site_hint = any(word in lowered for word in ["site", "website", "daraz", "amazon", "youtube", "shop", "সাইট", "দোকান"])
        return site_hint or "product" in lowered or "প্রডাক্ট" in lowered
