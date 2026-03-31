"""
NOVA Browser Tool
Playwright + CDP = সম্পূর্ণ browser control + reverse engineering
Supports headless mode for servers without display (auto-detected via DISPLAY env var)
"""
import asyncio
import base64
import json
import os
import platform
import re
from pathlib import Path
from typing import Optional, Any
from loguru import logger
from runtime.browser_runtime import normalize_browser_name, detect_available_browser, detect_system_default_browser
from tools.base import BaseTool, ToolResult

_PLATFORM = platform.system()

HEADLESS_SITE_PROFILES = {
    "daraz": {
        "match": ("daraz.com.bd", "daraz"),
        "search_url": "https://www.daraz.com.bd/catalog/?q={query}",
        "selectors": [
            "div[data-qa-locator='product-item']",
            "[data-qa-locator='product-item']",
            ".gridItem--Yd0sa",
        ],
    },
    "youtube": {
        "match": ("youtube.com", "youtube"),
        "search_url": "https://www.youtube.com/results?search_query={query}",
        "selectors": [
            "ytd-video-renderer",
            "a#video-title",
        ],
    },
    "duckduckgo": {
        "match": ("duckduckgo.com", "search"),
        "search_url": "https://duckduckgo.com/?q={query}",
        "selectors": [
            "article[data-testid='result']",
            "[data-layout='organic']",
            ".result",
        ],
    },
}

SITE_DOMAINS = {
    "daraz": "daraz.com.bd",
    "youtube": "youtube.com",
    "amazon": "amazon.com",
    "wikipedia": "wikipedia.org",
    "google": "google.com",
}


def _is_headless(override: Optional[bool] = None) -> bool:
    """Auto-detect headless mode: no DISPLAY on Linux = headless server"""
    if override is not None:
        return override
    if _PLATFORM == "Linux" and not os.environ.get("DISPLAY"):
        return True
    # Check config flag if available
    try:
        import yaml
        cfg = yaml.safe_load(open("config.yaml"))
        return cfg.get("browser", {}).get("headless", False)
    except Exception:
        return False


class BrowserTool(BaseTool):
    name = "browser_tool"

    def __init__(self, headless_override: Optional[bool] = None, browser_preference: str = "chromium",
                 runtime_manager=None):
        self._playwright = None  # Store to prevent GC and allow proper cleanup
        self._browser = None
        self._context = None
        self._page = None
        self._network_log: list = []
        self._ws_messages: list = []
        self._headless_override = headless_override
        self._browser_preference = normalize_browser_name(browser_preference)
        self._active_browser_signature: tuple[str, Optional[bool]] | None = None
        self._actual_browser = self._browser_preference
        self._last_visible_action = ""
        self._last_results_collected = 0
        self._runtime_manager = runtime_manager
        self._fallback_browser_used = ""
        self._last_obstruction = ""
        self._last_retry_reason = ""
        self._last_error_class = ""
        # Persistent profile — read from config if enabled
        self._persistent_profile_dir = ""
        try:
            import yaml
            cfg = yaml.safe_load(open("config.yaml"))
            if cfg.get("browser", {}).get("persistent_profile", False):
                self._persistent_profile_dir = "data/browser_profile"
        except Exception:
            pass

    def _headless_site_profile(self, url: str = "", site_hint: str = "", mode: str = "") -> dict[str, Any]:
        haystack = f"{url} {site_hint} {mode}".lower()
        for profile in HEADLESS_SITE_PROFILES.values():
            if any(token in haystack for token in profile["match"]):
                return profile
        return HEADLESS_SITE_PROFILES["duckduckgo"]

    def _selector_variants(self, selector: str) -> list[str]:
        return [part.strip() for part in selector.split("|") if part.strip()] if "|" in selector else [selector]

    async def _headless_extract_items(self, page, selector: str, max_results: int) -> list[dict[str, Any]]:
        for candidate in self._selector_variants(selector):
            try:
                items = await page.evaluate(
                    """([sel, limit]) => {
                        const els = Array.from(document.querySelectorAll(sel)).slice(0, limit);
                        return els.map((el, idx) => ({
                            index: idx + 1,
                            title: (el.querySelector('a,h3,h2,h4,[title]')?.textContent || el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 240),
                            text: (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 320),
                            url: el.href || (el.querySelector('a') ? el.querySelector('a').href : ''),
                            price: ((el.innerText || el.textContent || '').match(/(?:৳|Tk|BDT|\\$|USD|€|£)\\s?[\\d,.]+/) || [''])[0],
                        })).filter(item => item.title || item.text || item.url);
                    }""",
                    [candidate, max_results],
                )
                if items:
                    return items
            except Exception:
                continue
        return []

    def _price_summary(self, items: list[dict[str, Any]]) -> str:
        prices = [item.get("price", "").strip() for item in items if item.get("price")]
        return ", ".join(prices[:3])

    def _price_value(self, value: str) -> float:
        if not value:
            return float("inf")
        normalized = re.sub(r"[^\d.]", "", value.replace(",", ""))
        try:
            return float(normalized)
        except Exception:
            return float("inf")

    def _extract_price_from_text(self, text: str) -> str:
        if not text:
            return ""
        match = re.search(r"(?:৳|Tk|BDT|\$|USD|€|£)\s?[\d,.]+", text)
        return match.group(0) if match else ""

    def _normalize_headless_query(self, query: str, site_hint: str = "", mode: str = "info") -> str:
        cleaned = (query or "").strip()
        lowered = cleaned.lower()
        for token in [site_hint, "daraz", "youtube", "amazon", "wikipedia", "google", "site:", "site", "website", "সাইট"]:
            if token:
                cleaned = re.sub(re.escape(token), " ", cleaned, flags=re.I)
        if mode == "product":
            patterns = [
                r"\bcheck\b", r"\bcompare\b", r"\blowest\b", r"\bprice\b", r"\bitem\b", r"\bitems\b",
                r"\blowest price\b", r"\bshow\b", r"\bfind\b", r"\bsearch\b", r"\band\b",
                r"কম দাম", r"সবচেয়ে কম", r"lowest price", r"দাম", r"চেক দাও", r"দেখাও", r"খুঁজে বের করো",
                r"\d+\s*টা\s*item", r"\d+\s*item", r"\d+\s*টা", r"\bএবং\b", r"\bদাও\b", r"\bএ\b", r"\bএর\b",
            ]
            for pattern in patterns:
                cleaned = re.sub(pattern, " ", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(online|best|show|find|search|lowest|price|items|item|and)\b", " ", cleaned, flags=re.I)
        cleaned = re.sub(r"[^\w\s\u0980-\u09FF-]", " ", cleaned)
        cleaned = re.sub(r"\b\d+\b", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or lowered or query

    def _rank_product_items(self, items: list[dict[str, Any]], query: str, limit: int = 8) -> list[dict[str, Any]]:
        query_terms = [term for term in re.findall(r"[\w\u0980-\u09FF]+", query.lower()) if len(term) > 1]
        ranked = []
        for item in items:
            title = (item.get("title") or item.get("text") or "").lower()
            price = item.get("price") or self._extract_price_from_text(item.get("text", ""))
            score = sum(1 for term in query_terms if term in title)
            ranked.append({
                **item,
                "price": price,
                "_score": score,
                "_price_value": self._price_value(price),
            })
        ranked.sort(key=lambda item: (-item["_score"], item["_price_value"], len(item.get("title", ""))))
        cleaned = []
        for item in ranked[:limit]:
            item.pop("_score", None)
            item.pop("_price_value", None)
            cleaned.append(item)
        return cleaned

    def _selector_candidates(self, selector: str) -> list[str]:
        selector = selector.strip()
        candidates = [selector]

        special_cases = {
            "input#search": [
                "input#search",
                "input[name='search_query']",
                "yt-searchbox input",
                "input[placeholder*='Search']",
                "input[placeholder*='search']",
            ],
            "input[name='search_query']": [
                "input[name='search_query']",
                "input#search",
                "yt-searchbox input",
                "input[placeholder*='Search']",
                "input[placeholder*='search']",
            ],
        }

        if selector in special_cases:
            candidates = special_cases[selector]
        elif "|" in selector:
            candidates = [part.strip() for part in selector.split("|") if part.strip()]

        seen = set()
        deduped = []
        for item in candidates:
            if item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped

    def _text_fallbacks(self, selector: str) -> list[tuple[str, str]]:
        fallbacks: list[tuple[str, str]] = []
        lower = selector.lower()

        login_keywords = ["login", "log in", "sign in", "signin", "account", "my account"]
        search_keywords = ["search", "search_query", "খুঁজুন", "সার্চ"]
        date_keywords = ["depart date", "departure date", "return date", "date", "travel date"]

        href_match = re.search(r'href\s*=\s*["\']([^"\']+)["\']', selector)
        if href_match:
            href = href_match.group(1).strip()
            fallbacks.append(("css", f'a[href="{href}"]'))
            if "/" in href:
                tail = href.rstrip("/").split("/")[-1]
                if tail:
                    fallbacks.append(("css", f'a[href*="{tail}"]'))
                    fallbacks.append(("text", tail.replace("-", " ")))

        if any(keyword in lower for keyword in login_keywords):
            for keyword in login_keywords:
                fallbacks.append(("role_link", keyword))
                fallbacks.append(("role_button", keyword))
                fallbacks.append(("text", keyword))

        if any(keyword in lower for keyword in search_keywords):
            for keyword in search_keywords:
                fallbacks.append(("placeholder", keyword))
                fallbacks.append(("label", keyword))
                fallbacks.append(("text", keyword))

        if any(keyword in lower for keyword in date_keywords):
            for keyword in date_keywords:
                fallbacks.append(("placeholder", keyword))
                fallbacks.append(("label", keyword))
                fallbacks.append(("css", f'input[placeholder*="{keyword.split()[0].capitalize()}"]'))
                fallbacks.append(("css", f'input[aria-label*="{keyword.split()[0].capitalize()}"]'))

        deduped: list[tuple[str, str]] = []
        seen = set()
        for item in fallbacks:
            if item not in seen and item[1]:
                deduped.append(item)
                seen.add(item)
        return deduped

    async def _resolve_selector(self, selector: str, timeout: int = 4000):
        await self._ensure_browser()
        last_error = None
        for candidate in self._selector_candidates(selector):
            locator = self._page.locator(candidate).first
            try:
                await locator.wait_for(state="visible", timeout=timeout)
                return candidate, locator
            except Exception as e:
                last_error = e
        for kind, value in self._text_fallbacks(selector):
            try:
                if kind == "role_link":
                    locator = self._page.get_by_role("link", name=re.compile(re.escape(value), re.I)).first
                elif kind == "role_button":
                    locator = self._page.get_by_role("button", name=re.compile(re.escape(value), re.I)).first
                elif kind == "placeholder":
                    locator = self._page.get_by_placeholder(re.compile(re.escape(value), re.I)).first
                elif kind == "label":
                    locator = self._page.get_by_label(re.compile(re.escape(value), re.I)).first
                elif kind == "css":
                    locator = self._page.locator(value).first
                else:
                    locator = self._page.get_by_text(re.compile(re.escape(value), re.I), exact=False).first
                await locator.wait_for(state="visible", timeout=max(1500, timeout // 2))
                return f"{kind}:{value}", locator
            except Exception as e:
                last_error = e
        raise last_error or RuntimeError(f"Selector not found: {selector}")

    async def _prepare_visible_action(self, selector: Optional[str] = None):
        await self._ensure_browser()
        try:
            await self._page.bring_to_front()
        except Exception:
            pass
        self._last_visible_action = f"focus browser{f' -> {selector}' if selector else ''}"
        if selector:
            try:
                _, locator = await self._resolve_selector(selector, timeout=1200)
                await locator.evaluate(
                    """el => {
                        const old = el.style.outline;
                        el.style.outline = '3px solid #ff7b00';
                        setTimeout(() => { el.style.outline = old; }, 1200);
                    }"""
                )
            except Exception:
                pass

    async def _record_browser_state(self, action: str = "", results_collected: int | None = None) -> dict[str, Any]:
        await self._ensure_browser()
        if action:
            self._last_visible_action = action
        if results_collected is not None:
            self._last_results_collected = results_collected
        if self._runtime_manager:
            self._runtime_manager.set_diagnostics(
                browser_engine_in_use="native",
                browser_session_ready=bool(self.has_live_session()),
                browser_use_ready=False,
                browser_last_obstruction=self._last_obstruction,
                browser_retry_reason=self._last_retry_reason,
            )
        return {
            "browser_mode": "native",
            "progress": "running",
            "active_browser": self._actual_browser,
            "page_url": self._page.url if self._page else "",
            "page_title": await self._page.title() if self._page else "",
            "visible_action": self._last_visible_action,
            "results_collected": self._last_results_collected,
            "browser_engine_in_use": "native",
            "browser_session_ready": self.has_live_session(),
            "browser_use_ready": False,
            "browser_last_obstruction": self._last_obstruction,
            "browser_retry_reason": self._last_retry_reason,
        }

    def _launch_spec(self, preference: Optional[str] = None) -> tuple[str, dict]:
        pref = (preference or self._browser_preference or "chromium").lower()
        if pref == "firefox":
            return "firefox", {"headless": _is_headless(self._headless_override)}
        if pref == "webkit":
            return "webkit", {"headless": _is_headless(self._headless_override)}
        if pref == "chrome":
            return "chromium", {"headless": _is_headless(self._headless_override), "channel": "chrome", "args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        if pref == "edge":
            return "chromium", {"headless": _is_headless(self._headless_override), "channel": "msedge", "args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        if pref == "brave":
            brave_paths = [
                "/usr/bin/brave-browser",
                "/snap/bin/brave",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            ]
            for path in brave_paths:
                if Path(path).exists():
                    return "chromium", {"headless": _is_headless(self._headless_override), "executable_path": path, "args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        return "chromium", {"headless": _is_headless(self._headless_override), "args": ["--no-sandbox", "--disable-dev-shm-usage"]}

    def _launch_fallback_candidates(self) -> list[str]:
        candidates: list[str] = []
        system_default = detect_system_default_browser()
        available = detect_available_browser(self._browser_preference)
        for item in [system_default, available, "chrome", "firefox", "brave", "edge", "webkit"]:
            normalized = normalize_browser_name(item) if item else ""
            if normalized and normalized not in candidates and normalized != self._browser_preference:
                candidates.append(normalized)
        return candidates

    async def _ensure_browser(self):
        signature = (self._browser_preference, self._headless_override)
        if self._active_browser_signature != signature and (self._browser or self._playwright):
            await self.close()

        if self._page and not self._page.is_closed():
            return
        try:
            from playwright.async_api import async_playwright
            # Close previous instances if they exist
            if self._browser:
                try:
                    await self._browser.close()
                except Exception:
                    pass
            if self._playwright:
                try:
                    await self._playwright.stop()
                except Exception:
                    pass

            engine_name, launch_kwargs = self._launch_spec()
            logger.debug(f"Launching browser (pref={self._browser_preference}, headless={launch_kwargs.get('headless')}, persistent={bool(self._persistent_profile_dir)})")
            self._playwright = await async_playwright().start()
            browser_engine = getattr(self._playwright, engine_name)

            if self._persistent_profile_dir:
                # Persistent context keeps cookies/sessions between runs
                import os as _os
                _os.makedirs(self._persistent_profile_dir, exist_ok=True)
                try:
                    self._context = await browser_engine.launch_persistent_context(
                        self._persistent_profile_dir,
                        headless=launch_kwargs.get("headless", False),
                        args=launch_kwargs.get("args", ["--no-sandbox", "--disable-dev-shm-usage"]),
                        viewport={"width": 1280, "height": 720},
                        user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                    )
                    self._browser = None  # persistent context has no separate browser object
                    self._actual_browser = self._browser_preference
                    self._fallback_browser_used = ""
                    logger.debug(f"Persistent browser context launched at {self._persistent_profile_dir}")
                except Exception as launch_error:
                    logger.warning(f"Persistent context launch failed, falling back to regular launch: {launch_error}")
                    self._persistent_profile_dir = ""
                    self._context = None
                    # Fall through to regular launch below
            if not self._persistent_profile_dir:
                try:
                    self._browser = await browser_engine.launch(**launch_kwargs)
                    self._actual_browser = self._browser_preference
                    self._fallback_browser_used = ""
                except Exception as launch_error:
                    preferred = (self._browser_preference or "chromium").lower()
                    fallback_candidates = ["chromium"] if preferred != "chromium" else self._launch_fallback_candidates()
                    if preferred != "chromium":
                        fallback_candidates += self._launch_fallback_candidates()
                    last_error = launch_error
                    launched = False
                    for fallback_browser in fallback_candidates:
                        try:
                            logger.warning(f"Preferred browser '{preferred}' unavailable, trying fallback '{fallback_browser}': {launch_error}")
                            engine_name, launch_kwargs = self._launch_spec(fallback_browser)
                            browser_engine = getattr(self._playwright, engine_name)
                            self._browser = await browser_engine.launch(**launch_kwargs)
                            self._actual_browser = fallback_browser
                            self._fallback_browser_used = fallback_browser
                            launched = True
                            break
                        except Exception as fallback_error:
                            last_error = fallback_error
                            continue
                    if not launched:
                        raise last_error
                self._context = await self._browser.new_context(
                    viewport={"width": 1280, "height": 720},
                    user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                )
            self._page = await self._context.new_page()
            # Network logging setup
            self._page.on("request", self._log_request)
            self._page.on("response", self._log_response)
            self._page.on("websocket", self._log_websocket)
            self._network_log.clear()
            self._ws_messages.clear()
            self._active_browser_signature = signature
            logger.debug("Browser initialized")
            if self._runtime_manager:
                self._runtime_manager.set_diagnostics(
                    browser_engine_in_use="native",
                    browser_session_ready=True,
                    browser_use_ready=False,
                    browser_retry_reason="",
                )
        except ImportError as e:
            raise RuntimeError(f"Playwright not installed: {e}") from e

    def set_headless_override(self, value: Optional[bool]) -> None:
        self._headless_override = value

    def set_browser_preference(self, value: str) -> None:
        self._browser_preference = normalize_browser_name(value)

    def set_persistent_profile(self, path: str) -> None:
        """Set persistent browser profile directory (keeps cookies/logins between sessions)"""
        self._persistent_profile_dir = path

    @staticmethod
    def _classify_error(error: str) -> str:
        """Classify browser errors into known categories for smarter replanning"""
        e = str(error)
        if "timeout" in e.lower() or "Timeout" in e:
            return "timeout"
        if "not found" in e.lower() or "locator" in e.lower() or "selector" in e.lower() or "waiting for" in e.lower():
            return "selector_not_found"
        if "net::" in e or "ERR_" in e or "Navigation" in e or "goto" in e.lower():
            return "navigation_error"
        if "captcha" in e.lower() or "reCAPTCHA" in e or "robot" in e.lower():
            return "captcha"
        if "429" in e or "rate" in e.lower() or "too many" in e.lower():
            return "rate_limited"
        if "403" in e or "Access Denied" in e or "blocked" in e.lower() or "Forbidden" in e:
            return "blocked"
        return "unknown"

    def has_live_session(self) -> bool:
        return bool(self._page and not self._page.is_closed())

    def matches_browser(self, browser: str) -> bool:
        candidate = normalize_browser_name(browser)
        actual = normalize_browser_name(self._actual_browser)
        preferred = normalize_browser_name(self._browser_preference)
        return candidate in {actual, preferred}

    async def focus_live_session(self) -> None:
        if self._page and not self._page.is_closed():
            try:
                await self._page.bring_to_front()
            except Exception:
                pass

    async def get_browser_info(self) -> ToolResult:
        try:
            await self._ensure_browser()
            return ToolResult(success=True, output={
                "preferred_browser": self._browser_preference,
                "actual_browser": self._actual_browser,
                "device_default_browser": detect_system_default_browser() or self._actual_browser,
                "fallback_browser_used": self._fallback_browser_used,
                "current_url": self._page.url if self._page else "",
                "title": await self._page.title() if self._page else "",
                "headless": _is_headless(self._headless_override),
                "has_live_session": self.has_live_session(),
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_observation(self) -> ToolResult:
        try:
            await self._ensure_browser()
            title = await self._page.title() if self._page else ""
            url = self._page.url if self._page else ""
            text = await self._page.evaluate("document.body ? document.body.innerText.slice(0, 1500) : ''")
            return ToolResult(success=True, output={
                "title": title,
                "url": url,
                "visible_text": text,
                "headless": _is_headless(self._headless_override),
                "actual_browser": self._actual_browser,
                "browser_session_ready": self.has_live_session(),
                "browser_use_ready": False,
                "browser_engine_in_use": "native",
                "browser_last_obstruction": self._last_obstruction,
                "browser_retry_reason": self._last_retry_reason,
            })
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def _dismiss_obstructions(self) -> tuple[bool, str]:
        await self._ensure_browser()
        patterns = [
            ("button", "accept"),
            ("button", "agree"),
            ("button", "got it"),
            ("button", "continue"),
            ("button", "not now"),
            ("button", "close"),
            ("button", "dismiss"),
            ("button", "skip"),
            ("button", "later"),
            ("button", "ok"),
            ("text", "Accept all"),
            ("text", "I agree"),
            ("text", "Continue"),
            ("text", "Not now"),
            ("text", "Close"),
        ]
        for role, text in patterns:
            try:
                if role == "button":
                    locator = self._page.get_by_role("button", name=re.compile(re.escape(text), re.I)).first
                else:
                    locator = self._page.get_by_text(re.compile(re.escape(text), re.I), exact=False).first
                await locator.wait_for(state="visible", timeout=500)
                await locator.click(timeout=1500)
                self._last_obstruction = f"dismissed modal/button: {text}"
                self._last_retry_reason = self._last_obstruction
                await asyncio.sleep(0.25)
                return True, self._last_obstruction
            except Exception:
                continue
        try:
            await self._page.keyboard.press("Escape")
            await asyncio.sleep(0.2)
        except Exception:
            pass
        try:
            removed = await self._page.evaluate(
                """() => {
                    const selectors = [
                      '[data-testid*="modal"]',
                      '[id*="modal"]',
                      '[role="dialog"]',
                      '[aria-modal="true"]',
                      '.modal',
                      '.dialog',
                      '.backdrop',
                      '.overlay'
                    ];
                    let changed = 0;
                    for (const sel of selectors) {
                      for (const el of document.querySelectorAll(sel)) {
                        const style = window.getComputedStyle(el);
                        if (style.position === 'fixed' || style.zIndex === '2147483647' || style.pointerEvents !== 'none') {
                          el.style.pointerEvents = 'none';
                          el.style.display = 'none';
                          changed += 1;
                        }
                      }
                    }
                    return changed;
                }"""
            )
            if removed:
                self._last_obstruction = f"removed obstructing overlay ({removed})"
                self._last_retry_reason = self._last_obstruction
                return True, self._last_obstruction
        except Exception:
            pass
        return False, ""

    async def dismiss_obstructions(self) -> ToolResult:
        try:
            dismissed, reason = await self._dismiss_obstructions()
            state = await self._record_browser_state(action=reason or "checked obstructions")
            return ToolResult(success=True, output={"dismissed": dismissed, "reason": reason, **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def ensure_interactable(self, selector: str, timeout: int = 3500) -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action(selector)
            last_error = None
            for attempt in range(2):
                try:
                    resolved, locator = await self._resolve_selector(selector, timeout=timeout)
                    await locator.scroll_into_view_if_needed(timeout=2000)
                    await locator.wait_for(state="visible", timeout=1500)
                    box = await locator.bounding_box()
                    if box:
                        state = await self._record_browser_state(action=f"interactable -> {resolved}")
                        return ToolResult(success=True, output={"selector": resolved, "box": box, **state})
                except Exception as exc:
                    last_error = exc
                dismissed, reason = await self._dismiss_obstructions()
                if dismissed:
                    await self._record_browser_state(action=reason)
            error_class = self._classify_error(str(last_error or selector))
            self._last_error_class = error_class
            logger.debug(f"Browser error classified: {error_class} — {str(last_error)[:100]}")
            return ToolResult(success=False, error=str(last_error or f"Element not interactable: {selector}"))
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def find_and_click_by_text_or_role(self, text: str, role: str = "button") -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action(text)
            candidates = []
            if role:
                candidates.append(self._page.get_by_role(role, name=re.compile(re.escape(text), re.I)).first)
            candidates.append(self._page.get_by_text(re.compile(re.escape(text), re.I), exact=False).first)
            last_error = None
            for locator in candidates:
                try:
                    await locator.wait_for(state="visible", timeout=1200)
                    await locator.click(timeout=3000)
                    state = await self._record_browser_state(action=f"click text/role -> {text}")
                    return ToolResult(success=True, output={"message": f"Clicked {text}", **state})
                except Exception as exc:
                    last_error = exc
            return ToolResult(success=False, error=str(last_error or f"Could not click text: {text}"))
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def verify_page_transition(self, previous_url: str = "", previous_title: str = "", expected_hint: str = "") -> ToolResult:
        try:
            await self._ensure_browser()
            current_url = self._page.url if self._page else ""
            current_title = await self._page.title() if self._page else ""
            visible_text = await self._page.evaluate("document.body ? document.body.innerText.slice(0, 2000) : ''")
            hint = (expected_hint or "").lower()
            changed = bool(current_url and current_url != previous_url) or bool(current_title and current_title != previous_title)
            hinted = bool(hint) and any(hint_part in (current_url + " " + current_title + " " + visible_text).lower() for hint_part in hint.split()[:4])
            state = await self._record_browser_state(action="verify page transition")
            return ToolResult(success=changed or hinted, output={
                "changed": changed,
                "hinted": hinted,
                "page_url": current_url,
                "page_title": current_title,
                "visible_text": visible_text,
                **state,
            }, error=None if (changed or hinted) else "Page transition not confirmed")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    def _log_request(self, request):
        try:
            post_data = request.post_data
        except Exception:
            post_data = None
        self._network_log.append({
            "type": "request",
            "url": request.url,
            "method": request.method,
            "headers": dict(request.headers),
            "post_data": post_data,
            "resource_type": request.resource_type
        })

    def _log_response(self, response):
        for entry in reversed(self._network_log):
            if entry.get("url") == response.url and entry.get("type") == "request":
                entry["response_status"] = response.status
                entry["response_headers"] = dict(response.headers)
                break

    def _log_websocket(self, ws):
        ws.on("framesent", lambda frame: self._ws_messages.append({
            "direction": "sent", "payload": frame.payload
        }))
        ws.on("framereceived", lambda frame: self._ws_messages.append({
            "direction": "received", "payload": frame.payload
        }))

    # === Navigation ===

    async def navigate(self, url: str) -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action()
            self._last_obstruction = ""
            self._last_retry_reason = ""
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            logger.info(f"Navigated to {url}")
            state = await self._record_browser_state(action=f"navigate -> {url}")
            return ToolResult(success=True, output={
                "message": f"Navigated to {url}",
                "url": state["page_url"],
                "title": state["page_title"],
                "page_url": state["page_url"],
                "page_title": state["page_title"],
                "visible_action": state["visible_action"],
                **state,
            })
        except Exception as e:
            logger.error(f"Navigation failed: {e}")
            return ToolResult(success=False, error=str(e))

    async def go_back(self) -> ToolResult:
        try:
            await self._page.go_back()
            return ToolResult(success=True, output="Went back")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def reload(self) -> ToolResult:
        try:
            await self._page.reload()
            return ToolResult(success=True, output="Reloaded")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Element Interaction ===

    async def click(self, selector: str) -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action(selector)
            last_error = None
            for attempt in range(3):
                try:
                    interactable = await self.ensure_interactable(selector, timeout=3500)
                    if interactable.success and isinstance(interactable.output, dict):
                        resolved = interactable.output.get("selector", selector)
                        _, locator = await self._resolve_selector(resolved, timeout=2000)
                    else:
                        resolved, locator = await self._resolve_selector(selector, timeout=3500)
                    await locator.click(timeout=5000)
                    state = await self._record_browser_state(action=f"click -> {resolved}")
                    return ToolResult(success=True, output={"message": f"Clicked: {resolved}", **state})
                except Exception as e:
                    last_error = e
                    error_text = str(e)
                    if "intercepts pointer events" in error_text.lower() or "another element" in error_text.lower():
                        self._last_obstruction = error_text[:240]
                    dismissed, reason = await self._dismiss_obstructions()
                    self._last_retry_reason = reason or error_text[:240]
                    if not dismissed and attempt >= 1:
                        break
            error_class = self._classify_error(str(last_error or selector))
            self._last_error_class = error_class
            logger.debug(f"Browser error classified: {error_class} — {str(last_error)[:100]}")
            return ToolResult(success=False, error=str(last_error or f"Could not click: {selector}"))
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def click_at(self, x: int, y: int) -> ToolResult:
        """Pixel-perfect click — যেকোনো জায়গায়"""
        try:
            await self._ensure_browser()
            await self._prepare_visible_action()
            await self._page.mouse.click(x, y)
            state = await self._record_browser_state(action=f"click_at -> ({x},{y})")
            return ToolResult(success=True, output={"message": f"Clicked at ({x},{y})", **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def type_in(self, selector: str, text: str, clear_first: bool = True) -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action(selector)
            last_error = None
            for attempt in range(3):
                try:
                    interactable = await self.ensure_interactable(selector, timeout=3500)
                    if interactable.success and isinstance(interactable.output, dict):
                        resolved = interactable.output.get("selector", selector)
                        _, locator = await self._resolve_selector(resolved, timeout=2000)
                    else:
                        resolved, locator = await self._resolve_selector(selector, timeout=3500)
                    if clear_first:
                        try:
                            await locator.fill("", timeout=5000)
                        except Exception:
                            pass
                    await locator.click(timeout=3000)
                    try:
                        await locator.fill(text, timeout=5000)
                    except Exception:
                        await locator.type(text, delay=50, timeout=5000)
                    typed_value = await locator.input_value(timeout=1500)
                    if text.strip() and text.strip() not in typed_value:
                        raise RuntimeError(f"Input verification failed for {resolved}")
                    state = await self._record_browser_state(action=f"type -> {resolved}")
                    return ToolResult(success=True, output={"message": f"Typed in {resolved}", "typed_value": typed_value, **state})
                except Exception as e:
                    last_error = e
                    error_text = str(e)
                    if "intercepts pointer events" in error_text.lower() or "another element" in error_text.lower():
                        self._last_obstruction = error_text[:240]
                    dismissed, reason = await self._dismiss_obstructions()
                    self._last_retry_reason = reason or error_text[:240]
                    if not dismissed and attempt >= 1:
                        break
            error_class = self._classify_error(str(last_error or selector))
            self._last_error_class = error_class
            logger.debug(f"Browser error classified: {error_class} — {str(last_error)[:100]}")
            return ToolResult(success=False, error=str(last_error or f"Could not type into: {selector}"))
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def search_text(self, selector: str, text: str, clear_first: bool = True, submit_key: str = "Enter") -> ToolResult:
        try:
            typed = await self.type_in(selector, text, clear_first=clear_first)
            if not typed.success:
                return typed
            await self._page.keyboard.press(submit_key)
            await self.wait_for_network_idle(timeout=5000)
            state = await self._record_browser_state(action=f"search -> {text}")
            return ToolResult(success=True, output={"message": f"Searched for {text}", "search_query": text, **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def hover(self, selector: str) -> ToolResult:
        try:
            await self._prepare_visible_action(selector)
            await self._page.hover(selector)
            return ToolResult(success=True, output=f"Hovered: {selector}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def select_option(self, selector: str, value: str) -> ToolResult:
        try:
            await self._prepare_visible_action(selector)
            await self._page.select_option(selector, value)
            return ToolResult(success=True, output=f"Selected {value} in {selector}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def upload_file(self, selector: str, file_path: str) -> ToolResult:
        try:
            await self._prepare_visible_action(selector)
            await self._page.set_input_files(selector, file_path)
            return ToolResult(success=True, output=f"Uploaded {file_path}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def handle_dialog(self, accept: bool = True, input_text: str = "") -> ToolResult:
        try:
            def handler(dialog):
                asyncio.ensure_future(
                    dialog.accept(input_text) if accept else dialog.dismiss()
                )
            self._page.on("dialog", handler)
            return ToolResult(success=True, output=f"Dialog handler set: {'accept' if accept else 'dismiss'}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def scroll_to(self, selector: str) -> ToolResult:
        try:
            resolved, locator = await self._resolve_selector(selector, timeout=3500)
            await locator.scroll_into_view_if_needed(timeout=5000)
            state = await self._record_browser_state(action=f"scroll_to -> {resolved}")
            return ToolResult(success=True, output={"message": f"Scrolled to {resolved}", **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Data Extraction ===

    async def get_text(self, selector: str) -> ToolResult:
        try:
            _, locator = await self._resolve_selector(selector, timeout=3500)
            text = await locator.inner_text(timeout=5000)
            return ToolResult(success=True, output=text)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_attribute(self, selector: str, attr: str) -> ToolResult:
        try:
            _, locator = await self._resolve_selector(selector, timeout=3500)
            val = await locator.get_attribute(attr, timeout=5000)
            return ToolResult(success=True, output=val)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_page_source(self) -> ToolResult:
        try:
            html = await self._page.content()
            return ToolResult(success=True, output=html)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_screenshot(self) -> ToolResult:
        try:
            buf = await self._page.screenshot()
            b64 = base64.b64encode(buf).decode()
            return ToolResult(success=True, output=b64)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def find_element_by_text(self, text: str) -> ToolResult:
        try:
            el = self._page.get_by_text(text, exact=False).first
            box = await el.bounding_box()
            return ToolResult(success=True, output=box)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_all_links(self) -> ToolResult:
        try:
            links = await self._page.eval_on_selector_all(
                "a[href]", "els => els.map(e => ({text: e.innerText, href: e.href}))"
            )
            return ToolResult(success=True, output=links)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === CDP - Reverse Engineering ===

    async def get_network_log(self, resource_type: Optional[str] = None) -> ToolResult:
        """সব request/response দেখো — reverse engineering"""
        try:
            log = self._network_log
            if resource_type:
                log = [x for x in log if x.get("resource_type") == resource_type]
            return ToolResult(success=True, output=log)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_api_endpoints(self) -> ToolResult:
        """XHR/fetch endpoints extract করো"""
        try:
            endpoints = [
                x for x in self._network_log
                if x.get("resource_type") in ["xhr", "fetch"]
            ]
            logger.info(f"Found {len(endpoints)} API endpoints")
            return ToolResult(success=True, output=endpoints)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def intercept_requests(self, url_pattern: str, block: bool = False) -> ToolResult:
        """Request intercept করো"""
        try:
            async def handler(route):
                if block:
                    await route.abort()
                else:
                    await route.continue_()
            await self._page.route(url_pattern, handler)
            logger.info(f"Intercepting: {url_pattern} (block={block})")
            return ToolResult(success=True, output=f"Intercepting: {url_pattern}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def modify_request(self, url_pattern: str, new_headers: dict = None, new_body: str = None) -> ToolResult:
        """Request modify করো — header/body inject"""
        try:
            async def handler(route, request):
                headers = {**request.headers, **(new_headers or {})}
                await route.continue_(headers=headers, post_data=new_body)
            await self._page.route(url_pattern, handler)
            logger.info(f"Modifying requests: {url_pattern}")
            return ToolResult(success=True, output=f"Modifying requests: {url_pattern}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def execute_js(self, code: str) -> ToolResult:
        """JavaScript inject করো"""
        try:
            result = await self._page.evaluate(code)
            return ToolResult(success=True, output=result)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_cookies(self) -> ToolResult:
        try:
            cookies = await self._context.cookies()
            return ToolResult(success=True, output=cookies)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def set_cookies(self, cookies: list) -> ToolResult:
        try:
            await self._context.add_cookies(cookies)
            return ToolResult(success=True, output="Cookies set")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_local_storage(self, key: Optional[str] = None) -> ToolResult:
        try:
            if key:
                val = await self._page.evaluate(f"localStorage.getItem('{key}')")
            else:
                val = await self._page.evaluate("JSON.stringify(localStorage)")
            return ToolResult(success=True, output=val)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def set_local_storage(self, key: str, value: str) -> ToolResult:
        try:
            await self._page.evaluate(f"localStorage.setItem('{key}', '{value}')")
            return ToolResult(success=True, output=f"Set localStorage[{key}]")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_websocket_messages(self) -> ToolResult:
        return ToolResult(success=True, output=self._ws_messages)

    async def get_response_body(self, url_pattern: str) -> ToolResult:
        """Specific URL-এর response body capture করো — CDP reverse engineering"""
        try:
            captured = {}

            async def capture_handler(route, request):
                resp = await route.fetch()
                try:
                    body = await resp.text()
                except Exception:
                    body = base64.b64encode(await resp.body()).decode()
                captured["body"] = body
                captured["status"] = resp.status
                captured["headers"] = dict(resp.headers)
                await route.fulfill(response=resp)

            await self._page.route(url_pattern, capture_handler)
            return ToolResult(success=True, output=captured)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Tab Management ===

    async def new_tab(self, url: str = "") -> ToolResult:
        try:
            self._page = await self._context.new_page()
            self._page.on("request", self._log_request)
            self._page.on("response", self._log_response)
            self._page.on("websocket", self._log_websocket)
            if url:
                await self._page.goto(url)
            return ToolResult(success=True, output="New tab opened")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def close_tab(self) -> ToolResult:
        try:
            await self._page.close()
            pages = self._context.pages
            if pages:
                self._page = pages[-1]
            return ToolResult(success=True, output="Tab closed")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_all_tabs(self) -> ToolResult:
        try:
            tabs = [{"index": i, "url": p.url, "title": await p.title()}
                    for i, p in enumerate(self._context.pages)]
            return ToolResult(success=True, output=tabs)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def switch_tab(self, index: int) -> ToolResult:
        try:
            pages = self._context.pages
            if index < len(pages):
                self._page = pages[index]
                await self._page.bring_to_front()
            return ToolResult(success=True, output=f"Switched to tab {index}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === Smart Waits ===

    async def wait_for_element(self, selector: str, timeout: int = 10000) -> ToolResult:
        try:
            interactable = await self.ensure_interactable(selector, timeout=min(timeout, 4000))
            if interactable.success and isinstance(interactable.output, dict):
                resolved = interactable.output.get("selector", selector)
            else:
                resolved, _ = await self._resolve_selector(selector, timeout=timeout)
            state = await self._record_browser_state(action=f"wait_for_element -> {resolved}")
            return ToolResult(success=True, output={"message": f"Element found: {resolved}", **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def wait_for_text(self, text: str, timeout: int = 10000) -> ToolResult:
        try:
            safe_text = text.replace("'", "\\'")
            await self._page.wait_for_function(
                f"document.body.innerText.includes('{safe_text}')", timeout=timeout
            )
            return ToolResult(success=True, output=f"Text found: {text}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def wait_for_network_idle(self, timeout: int = 5000) -> ToolResult:
        try:
            await self._page.wait_for_load_state("networkidle", timeout=timeout)
            return ToolResult(success=True, output="Network idle")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    # === New Methods (Phase 3C/3D) ===

    async def go_forward(self) -> ToolResult:
        try:
            await self._page.go_forward()
            return ToolResult(success=True, output="Went forward")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def scroll_page(self, direction: str = "down", amount: int = 500) -> ToolResult:
        """Page scroll করো — direction: up/down/left/right"""
        try:
            await self._ensure_browser()
            await self._prepare_visible_action()
            if direction in {"left", "right"}:
                delta = -amount if direction == "left" else amount
                await self._page.evaluate("(dx) => window.scrollBy(dx, 0)", delta)
            else:
                delta = -amount if direction == "up" else amount
                await self._page.mouse.wheel(0, delta)
            state = await self._record_browser_state(action=f"scroll_page -> {direction} {amount}px")
            return ToolResult(success=True, output={"message": f"Scrolled {direction} {amount}px", **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def extract_text(self) -> ToolResult:
        """Page-এর সব visible text extract করো"""
        try:
            await self._ensure_browser()
            await self._prepare_visible_action()
            text = await self._page.evaluate("document.body.innerText")
            return ToolResult(success=True, output=text[:10000])  # limit to 10k chars
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def press_key(self, key: str = "Enter") -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action()
            await self._page.keyboard.press(key)
            return ToolResult(success=True, output=f"Pressed {key}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def query_elements(self, selector: str, limit: int = 10) -> ToolResult:
        try:
            await self._ensure_browser()
            await self._prepare_visible_action(selector)
            best_selector = ""
            best_items: list[dict[str, Any]] = []
            candidates = self._selector_candidates(selector)
            for candidate in candidates:
                try:
                    collection = self._page.locator(candidate)
                    count = await collection.count()
                    if count <= 0:
                        continue
                    items = await collection.evaluate_all(
                        """(els, limit) => els.slice(0, limit).map((el, idx) => ({
                            index: idx + 1,
                            text: (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' '),
                            href: el.href || (el.querySelector && el.querySelector('a') ? el.querySelector('a').href : ''),
                            aria_label: el.getAttribute ? (el.getAttribute('aria-label') || '') : '',
                            title: (el.getAttribute && (el.getAttribute('title') || el.getAttribute('aria-label'))) || (el.querySelector && el.querySelector('[title]') ? el.querySelector('[title]').getAttribute('title') : ''),
                        })).filter(item => item.text || item.href || item.title)""",
                        limit,
                    )
                    if len(items) > len(best_items):
                        best_selector = candidate
                        best_items = items
                except Exception:
                    continue
            if not best_items:
                return ToolResult(success=False, error=f"No matching elements collected for selector: {selector}")
            state = await self._record_browser_state(action=f"query_elements -> {best_selector or selector}", results_collected=len(best_items))
            return ToolResult(success=True, output={"selector": best_selector or selector, "items": best_items, **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def progressive_collect(self, selector: str, limit: int = 10, max_scrolls: int = 8,
                                  scroll_amount: int = 900) -> ToolResult:
        try:
            await self._ensure_browser()
            seen: dict[str, dict[str, Any]] = {}
            stalled_rounds = 0
            rounds = 0
            for index in range(max_scrolls + 1):
                rounds = index + 1
                batch = await self.query_elements(selector, limit=limit)
                if batch.success and isinstance(batch.output, dict):
                    for item in batch.output.get("items", []):
                        key = item.get("href") or item.get("text") or f"item-{len(seen)+1}"
                        if key not in seen:
                            seen[key] = item
                if len(seen) >= limit:
                    break
                before = len(seen)
                await self.scroll_page(direction="down", amount=scroll_amount)
                await self.wait_for_network_idle(timeout=4000)
                after_preview = await self.query_elements(selector, limit=limit)
                after = len(seen)
                if after_preview.success and isinstance(after_preview.output, dict):
                    for item in after_preview.output.get("items", []):
                        key = item.get("href") or item.get("text") or f"item-{len(seen)+1}"
                        if key not in seen:
                            seen[key] = item
                    after = len(seen)
                if after == before:
                    stalled_rounds += 1
                    if stalled_rounds >= 2:
                        break
                else:
                    stalled_rounds = 0
            items = list(seen.values())[:limit]
            state = await self._record_browser_state(action="progressive_collect", results_collected=len(items))
            if not items:
                return ToolResult(success=False, error=f"No matching elements collected for selector: {selector}", output={"selector": selector, "items": [], "scroll_rounds": rounds, **state})
            return ToolResult(success=True, output={"selector": selector, "items": items, "scroll_rounds": rounds, **state})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def click_result_by_index(self, selector: str, index: int = 3, max_scrolls: int = 8,
                                    scroll_amount: int = 900) -> ToolResult:
        try:
            await self._ensure_browser()
            target = max(1, index)
            for _ in range(max_scrolls + 1):
                batch = await self.query_elements(selector, limit=max(target, 10))
                if batch.success and isinstance(batch.output, dict):
                    items = batch.output.get("items", [])
                    collection = self._page.locator(batch.output.get("selector", selector))
                    if len(items) >= target:
                        chosen = items[target - 1]
                        chosen_url = chosen.get("url", "").strip()
                        if chosen_url:
                            await self._page.goto(chosen_url, wait_until="domcontentloaded", timeout=20000)
                            state = await self._record_browser_state(action=f"click_result_by_index -> {target}", results_collected=len(items))
                            return ToolResult(success=True, output={"selected_index": target, "selected_item": chosen, **state})
                        locator = collection.nth(target - 1)
                        await locator.scroll_into_view_if_needed(timeout=5000)
                        click_targets = [
                            locator.locator("a#video-title").first,
                            locator.get_by_role("link").first,
                            locator.locator("a").first,
                            locator,
                        ]
                        last_error = None
                        clicked = False
                        for candidate in click_targets:
                            try:
                                await candidate.scroll_into_view_if_needed(timeout=5000)
                                await candidate.click(timeout=4000)
                                clicked = True
                                break
                            except Exception as e:
                                last_error = e
                        if not clicked and last_error:
                            raise last_error
                        state = await self._record_browser_state(action=f"click_result_by_index -> {target}", results_collected=len(items))
                        return ToolResult(success=True, output={"selected_index": target, "selected_item": chosen, **state})
                await self.scroll_page(direction="down", amount=scroll_amount)
                await self.wait_for_network_idle(timeout=4000)
            return ToolResult(success=False, error=f"Could not find result #{target} after scrolling")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def get_element_screenshot(self, selector: str) -> ToolResult:
        """Specific element-এর screenshot নাও"""
        try:
            await self._ensure_browser()
            el = self._page.locator(selector).first
            buf = await el.screenshot()
            b64 = base64.b64encode(buf).decode()
            return ToolResult(success=True, output=b64)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def download_file(self, url: str) -> ToolResult:
        """Browser context-এ file download করো"""
        try:
            await self._ensure_browser()
            async with self._page.expect_download() as download_info:
                await self._page.goto(url)
            download = await download_info.value
            save_path = f"./data/downloads/{download.suggested_filename}"
            await download.save_as(save_path)
            return ToolResult(success=True, output=f"Downloaded: {save_path}")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def reverse_engineer_api(self, url: str, actions: list = None) -> ToolResult:
        """
        URL navigate করো, actions trigger করো, সব API calls capture করো
        actions: list of {"type": "click/type/wait", "selector": "...", "text": "..."}
        """
        try:
            await self._ensure_browser()
            # Clear network log
            self._network_log.clear()

            # Navigate
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await self._page.wait_for_load_state("networkidle", timeout=10000)

            # Execute actions if provided
            if actions:
                for action in actions:
                    act_type = action.get("type", "")
                    selector = action.get("selector", "")
                    text = action.get("text", "")
                    try:
                        if act_type == "click" and selector:
                            await self._page.click(selector, timeout=5000)
                        elif act_type == "type" and selector:
                            await self._page.type(selector, text, delay=50)
                        elif act_type == "wait":
                            await asyncio.sleep(float(text or 2))
                        elif act_type == "scroll":
                            await self._page.mouse.wheel(0, 500)
                        await asyncio.sleep(0.5)
                    except Exception as act_err:
                        logger.warning(f"Action failed: {act_type} {selector}: {act_err}")

            # Wait for any remaining requests
            try:
                await self._page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass

            # Extract API endpoints
            api_calls = [
                {
                    "url": x["url"],
                    "method": x["method"],
                    "resource_type": x.get("resource_type", ""),
                    "post_data": x.get("post_data"),
                    "response_status": x.get("response_status"),
                    "response_headers": x.get("response_headers", {})
                }
                for x in self._network_log
                if x.get("resource_type") in ["xhr", "fetch"]
            ]

            # Also capture interesting non-API requests
            other_requests = [
                {"url": x["url"], "type": x.get("resource_type", "")}
                for x in self._network_log
                if x.get("resource_type") not in ["xhr", "fetch", "image", "font", "stylesheet"]
            ]

            result = {
                "page_url": self._page.url,
                "page_title": await self._page.title(),
                "api_endpoints": api_calls,
                "total_requests": len(self._network_log),
                "api_count": len(api_calls),
                "other_requests": other_requests[:20]
            }

            logger.info(f"Reverse engineered {url}: {len(api_calls)} API endpoints found")
            return ToolResult(success=True, output=result)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def export_network_capture(self, path: str, include_full_log: bool = True) -> ToolResult:
        """Current network capture JSON file-এ save করো"""
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "page_url": self._page.url if self._page else "",
                "captured_at": os.environ.get("TZ", ""),
                "entry_count": len(self._network_log),
                "entries": self._network_log if include_full_log else [
                    {
                        "url": entry.get("url"),
                        "method": entry.get("method"),
                        "resource_type": entry.get("resource_type"),
                        "response_status": entry.get("response_status"),
                    }
                    for entry in self._network_log
                ],
            }
            Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return ToolResult(success=True, output={"path": str(Path(path).resolve()), "entries": len(self._network_log)})
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def headless_fetch(self, url: str, extract_selector: str = "",
                              search_text: str = "", search_selector: str = "",
                              max_results: int = 15) -> ToolResult:
        """
        Headless browser দিয়ে URL থেকে data extract করো।
        Main visible browser session affect করে না — parallel চলে।

        Use for: flight search, prices, news, weather, Wikipedia, general info gathering.
        NOT for: YouTube play, interactive apps, reverse engineering, login.

        Args:
            url: fetch করার URL
            extract_selector: CSS selector থেকে structured items নেবে (empty = full page text)
            search_text: search input-এ type করার text
            search_selector: search input-এর CSS selector
            max_results: maximum items to extract (default 15)
        """
        try:
            from playwright.async_api import async_playwright
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
                )
                page = await browser.new_page(
                    viewport={"width": 1280, "height": 900},
                    user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )

                # Navigate
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)

                # Try to dismiss cookie/consent overlays
                for dismiss_text in ["Accept all", "Accept", "I agree", "Agree", "OK", "Got it", "Continue"]:
                    try:
                        btn = page.get_by_role("button", name=re.compile(re.escape(dismiss_text), re.I)).first
                        await btn.wait_for(state="visible", timeout=1000)
                        await btn.click(timeout=2000)
                        await page.wait_for_load_state("networkidle", timeout=3000)
                        break
                    except Exception:
                        continue

                # Search if needed
                if search_text and search_selector:
                    try:
                        await page.fill(search_selector, search_text, timeout=5000)
                        await page.keyboard.press("Enter")
                        await page.wait_for_load_state("networkidle", timeout=12000)
                    except Exception as search_err:
                        logger.warning(f"headless_fetch search failed: {search_err}")

                current_url = page.url
                title = await page.title()

                if extract_selector:
                    items = await self._headless_extract_items(page, extract_selector, max_results)
                    if not items:
                        await browser.close()
                        return ToolResult(success=False, error=f"No matching elements collected for selector: {extract_selector}")
                    await browser.close()
                    return ToolResult(success=True, output={
                        "mode": "headless_fetch",
                        "url": current_url,
                        "title": title,
                        "page_url": current_url,
                        "page_title": title,
                        "items": items,
                        "extracted_items": items,
                        "count": len(items),
                        "result_count": len(items),
                        "price_summary": self._price_summary(items),
                    })
                else:
                    # Full page text — পুরো page-এর text সংগ্রহ করো
                    text = await page.evaluate(
                        "document.body ? document.body.innerText.replace(/\\s+/g, ' ').slice(0, 6000) : ''"
                    )
                    await browser.close()
                    return ToolResult(success=True, output={
                        "mode": "headless_fetch",
                        "url": current_url,
                        "title": title,
                        "page_url": current_url,
                        "page_title": title,
                        "text": text,
                        "extracted_items": [{"index": 1, "text": text[:500], "href": current_url}],
                        "result_count": 1 if text else 0,
                        "price_summary": "",
                    })
        except Exception as e:
            logger.error(f"headless_fetch failed: {e}")
            return ToolResult(success=False, error=str(e))

    async def headless_task(self, query: str, site_hint: str = "", mode: str = "info", url: str = "") -> ToolResult:
        try:
            normalized_query = self._normalize_headless_query(query, site_hint=site_hint, mode=mode)
            profile = self._headless_site_profile(url=url, site_hint=site_hint, mode=mode)
            target_url = url or profile["search_url"].format(query=normalized_query.replace(" ", "+"))
            selector = "|".join(profile.get("selectors", []))
            result = await self.headless_fetch(
                target_url,
                extract_selector=selector,
                max_results=8 if mode == "product" else 6,
            )
            if not result.success and site_hint and site_hint in SITE_DOMAINS:
                fallback_query = f"site:{SITE_DOMAINS[site_hint]} {normalized_query}"
                fallback = await self.headless_fetch(
                    HEADLESS_SITE_PROFILES["duckduckgo"]["search_url"].format(query=fallback_query.replace(" ", "+")),
                    extract_selector="|".join(HEADLESS_SITE_PROFILES["duckduckgo"]["selectors"]),
                    max_results=6 if mode == "product" else 5,
                )
                if not fallback.success:
                    return result
                output = dict(fallback.output or {})
                items = output.get("items") or output.get("extracted_items", [])
                normalized_items = []
                for item in items[:6]:
                    text = item.get("text", "")
                    normalized_items.append({
                        **item,
                        "title": item.get("title") or text[:120],
                        "price": item.get("price") or self._extract_price_from_text(text),
                        "source": "search_fallback",
                    })
                normalized_items = self._rank_product_items(normalized_items, normalized_query, limit=6)
                output["items"] = normalized_items
                output["extracted_items"] = normalized_items
                output["result_count"] = len(normalized_items)
                output["price_summary"] = self._price_summary(normalized_items)
                output["source_site"] = site_hint
                output["query"] = normalized_query
                output["mode"] = "headless_fetch"
                output["page_url"] = output.get("page_url", "")
                output["page_title"] = output.get("page_title", "")
                output["fallback_used"] = "duckduckgo_site_search"
                return ToolResult(success=bool(normalized_items), output=output, error=None if normalized_items else result.error)
            if not result.success:
                return result
            output = dict(result.output or {})
            if mode == "product":
                items = output.get("items") or output.get("extracted_items") or []
                ranked_items = self._rank_product_items(items, normalized_query, limit=8)
                output["items"] = ranked_items
                output["extracted_items"] = ranked_items
                output["result_count"] = len(ranked_items)
                output["price_summary"] = self._price_summary(ranked_items)
            output["source_site"] = site_hint or profile["match"][0]
            output["query"] = normalized_query
            output["mode"] = "headless_fetch"
            return ToolResult(success=True, output=output)
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def close(self) -> ToolResult:
        try:
            if self._browser:
                await self._browser.close()
                self._browser = None
            elif self._context:
                # Persistent context case — no separate browser object, just close context
                await self._context.close()
                self._context = None
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
            self._page = None
            self._context = None
            logger.info("Browser closed")
            self._actual_browser = self._browser_preference
            self._active_browser_signature = None
            self._last_obstruction = ""
            self._last_retry_reason = ""
            if self._runtime_manager:
                self._runtime_manager.set_diagnostics(
                    browser_engine_in_use="native",
                    browser_session_ready=False,
                    browser_use_ready=False,
                    browser_last_obstruction="",
                    browser_retry_reason="",
                )
            return ToolResult(success=True, output="Browser closed")
        except Exception as e:
            return ToolResult(success=False, error=str(e))
