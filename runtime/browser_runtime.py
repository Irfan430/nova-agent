from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Optional


SUPPORTED_BROWSERS = {"chromium", "chrome", "firefox", "edge", "brave", "webkit"}
_PLATFORM = platform.system()

_DESKTOP_BROWSER_HINTS = {
    "chromium": "chromium",
    "chromium-browser": "chromium",
    "google-chrome": "chrome",
    "chrome": "chrome",
    "firefox": "firefox",
    "org.mozilla.firefox": "firefox",
    "microsoft-edge": "edge",
    "msedge": "edge",
    "brave-browser": "brave",
    "brave": "brave",
    "safari": "webkit",
    "webkit": "webkit",
}

_BROWSER_COMMANDS = {
    "chromium": ["chromium", "chromium-browser"],
    "chrome": ["google-chrome", "chrome"],
    "firefox": ["firefox"],
    "edge": ["microsoft-edge", "msedge"],
    "brave": ["brave-browser", "brave"],
}


def normalize_browser_name(value: str | None) -> str:
    lowered = (value or "chromium").strip().lower()
    if lowered not in SUPPORTED_BROWSERS:
        return "chromium"
    return lowered


def browser_name_from_hint(value: str | None) -> str:
    lowered = (value or "").strip().lower()
    if not lowered:
        return ""
    for hint, browser in _DESKTOP_BROWSER_HINTS.items():
        if hint in lowered:
            return browser
    return ""


def detect_system_default_browser() -> str:
    env_browser = browser_name_from_hint(os.environ.get("BROWSER", ""))
    if env_browser:
        return env_browser

    if _PLATFORM == "Linux":
        commands = [
            ["xdg-settings", "get", "default-web-browser"],
            ["xdg-mime", "query", "default", "x-scheme-handler/http"],
            ["gio", "mime", "x-scheme-handler/http"],
        ]
        for command in commands:
            if not shutil.which(command[0]):
                continue
            try:
                result = subprocess.run(command, capture_output=True, text=True, timeout=5)
                output = " ".join([result.stdout.strip(), result.stderr.strip()]).strip()
                detected = browser_name_from_hint(output)
                if detected:
                    return detected
            except Exception:
                continue

    if _PLATFORM == "Darwin":
        return "webkit"

    for browser, commands in _BROWSER_COMMANDS.items():
        if any(shutil.which(cmd) for cmd in commands):
            return browser
    return ""


def detect_available_browser(preferred: str | None = None) -> str:
    candidate = normalize_browser_name(preferred) if preferred else ""
    if candidate:
        if candidate == "webkit" and _PLATFORM == "Darwin":
            return candidate
        if any(shutil.which(cmd) for cmd in _BROWSER_COMMANDS.get(candidate, [])):
            return candidate
    system_default = detect_system_default_browser()
    if system_default and system_default != candidate:
        if system_default == "webkit" and _PLATFORM == "Darwin":
            return system_default
        if any(shutil.which(cmd) for cmd in _BROWSER_COMMANDS.get(system_default, [])):
            return system_default
    for browser in ["chromium", "chrome", "firefox", "brave", "edge", "webkit"]:
        if browser == "webkit" and _PLATFORM == "Darwin":
            return browser
        if any(shutil.which(cmd) for cmd in _BROWSER_COMMANDS.get(browser, [])):
            return browser
    return candidate or "chromium"


@dataclass
class BrowserPreflightResult:
    default_browser: str
    requested_browser: str
    active_browser: str
    browser_preflight: str
    browser_reused: bool
    active_browser_source: str
    owner: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "default_browser": self.default_browser,
            "requested_browser": self.requested_browser,
            "active_browser": self.active_browser,
            "browser_preflight": self.browser_preflight,
            "browser_reused": self.browser_reused,
            "active_browser_source": self.active_browser_source,
            "owner": self.owner,
        }


class BrowserRuntimeManager:
    def __init__(self, default_browser: str = "chromium"):
        self.default_browser = normalize_browser_name(default_browser)
        self.active_owner = ""
        self.active_browser = self.default_browser
        self.requested_browser = ""
        self.browser_preflight = ""
        self.browser_reused = False
        self.active_browser_source = ""
        self.browser_engine_in_use = "native"
        self.browser_session_ready = False
        self.browser_use_ready = False
        self.browser_last_obstruction = ""
        self.browser_retry_reason = ""
        self._tools: dict[str, Any] = {}

    def bind_tools(self, browser_tool=None, smart_browser_tool=None) -> None:
        if browser_tool is not None:
            self._tools["browser_tool"] = browser_tool
        if smart_browser_tool is not None:
            self._tools["smart_browser_tool"] = smart_browser_tool

    def set_default_browser(self, browser: str) -> None:
        self.default_browser = normalize_browser_name(browser)
        if not self.requested_browser:
            self.active_browser = self.default_browser

    def get_state(self) -> dict[str, Any]:
        return {
            "default_browser": self.default_browser,
            "requested_browser": self.requested_browser,
            "active_browser": self.active_browser,
            "browser_preflight": self.browser_preflight,
            "browser_reused": self.browser_reused,
            "active_browser_source": self.active_browser_source,
            "active_owner": self.active_owner,
            "browser_engine_in_use": self.browser_engine_in_use,
            "browser_session_ready": self.browser_session_ready,
            "browser_use_ready": self.browser_use_ready,
            "browser_last_obstruction": self.browser_last_obstruction,
            "browser_retry_reason": self.browser_retry_reason,
        }

    def set_diagnostics(
        self,
        *,
        browser_engine_in_use: str | None = None,
        browser_session_ready: bool | None = None,
        browser_use_ready: bool | None = None,
        browser_last_obstruction: str | None = None,
        browser_retry_reason: str | None = None,
    ) -> None:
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

    async def prepare_for(self, owner: str, requested_browser: str | None, computer_tool) -> BrowserPreflightResult:
        effective_browser = normalize_browser_name(requested_browser or self.default_browser)
        self.requested_browser = normalize_browser_name(requested_browser) if requested_browser else ""
        target_tool = self._tools.get(owner)
        other_tools = {name: tool for name, tool in self._tools.items() if name != owner}

        if (
            target_tool
            and hasattr(target_tool, "has_live_session")
            and target_tool.has_live_session()
            and hasattr(target_tool, "matches_browser")
            and target_tool.matches_browser(effective_browser)
        ):
            if hasattr(target_tool, "focus_live_session"):
                await target_tool.focus_live_session()
            self.active_owner = owner
            self.browser_engine_in_use = "native" if owner == "browser_tool" else "browser-use"
            self.browser_session_ready = True
            self.browser_use_ready = owner == "smart_browser_tool"
            self.browser_last_obstruction = ""
            self.browser_retry_reason = ""
            self.active_browser = effective_browser
            self.browser_preflight = f"reused controlled {effective_browser} session"
            self.browser_reused = True
            self.active_browser_source = "nova_session"
            return BrowserPreflightResult(
                default_browser=self.default_browser,
                requested_browser=self.requested_browser,
                active_browser=self.active_browser,
                browser_preflight=self.browser_preflight,
                browser_reused=self.browser_reused,
                active_browser_source=self.active_browser_source,
                owner=owner,
            )

        if target_tool and hasattr(target_tool, "set_browser_preference"):
            target_tool.set_browser_preference(effective_browser)

        screen_match = await computer_tool.execute("find_browser_window", preferred_browser=effective_browser)
        matched_window = screen_match.output if screen_match.success and isinstance(screen_match.output, dict) else {}
        if matched_window.get("found"):
            await computer_tool.execute(
                "focus_browser_window",
                preferred_browser=effective_browser,
                title=matched_window.get("title", ""),
            )
            self.browser_preflight = f"focused existing {matched_window.get('browser', effective_browser)} window"
            self.browser_reused = True
            self.active_browser_source = "existing_window"
            self.active_browser = matched_window.get("browser", effective_browser)
        else:
            any_window = await computer_tool.execute("find_browser_window", preferred_browser="")
            any_output = any_window.output if any_window.success and isinstance(any_window.output, dict) else {}
            if any_output.get("found"):
                self.browser_preflight = (
                    f"found {any_output.get('browser', 'browser')} on screen, preparing controlled {effective_browser}"
                )
                self.browser_reused = False
                self.active_browser_source = "nova_session"
            else:
                self.browser_preflight = f"no browser on screen, launching controlled {effective_browser}"
                self.browser_reused = False
                self.active_browser_source = "nova_session"
            self.active_browser = effective_browser

        for other_name, other_tool in other_tools.items():
            if not hasattr(other_tool, "has_live_session") or not other_tool.has_live_session():
                continue
            if hasattr(other_tool, "close"):
                await other_tool.close()

        self.active_owner = owner
        self.browser_engine_in_use = "native" if owner == "browser_tool" else "browser-use"
        self.browser_session_ready = owner == "browser_tool"
        self.browser_use_ready = False
        self.browser_last_obstruction = ""
        self.browser_retry_reason = ""
        return BrowserPreflightResult(
            default_browser=self.default_browser,
            requested_browser=self.requested_browser,
            active_browser=self.active_browser,
            browser_preflight=self.browser_preflight,
            browser_reused=self.browser_reused,
            active_browser_source=self.active_browser_source,
            owner=owner,
        )

    def restore_default_browser(self) -> str:
        self.requested_browser = ""
        self.active_browser = self.default_browser
        self.browser_engine_in_use = "native"
        self.browser_session_ready = False
        self.browser_use_ready = False
        self.browser_last_obstruction = ""
        self.browser_retry_reason = ""
        return self.default_browser
