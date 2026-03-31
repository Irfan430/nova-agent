"""
NOVA Vision Module
Screenshot → Qwen-VL → description
Includes exponential backoff retry on API errors
"""
import asyncio
import json
import os
import random
import re
import httpx
import yaml
from loguru import logger
from pathlib import Path
from dotenv import load_dotenv


load_dotenv()


class ScreenReader:

    def __init__(self):
        config = yaml.safe_load(open("config.yaml"))
        self.model = config["models"]["vision"]
        self.api_key = os.getenv("OPENROUTER_API_KEY")
        self.base_url = config["openrouter"]["base_url"]
        logger.debug(f"ScreenReader initialized with model: {self.model}")

    async def _post_with_retry(self, payload: dict, max_retries: int = 3) -> dict:
        """API call with exponential backoff retry"""
        last_error: Exception = RuntimeError("No attempts made")
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {self.api_key}",
                            "Content-Type": "application/json"
                        },
                        json=payload
                    )
                    resp.raise_for_status()
                    return resp.json()
            except httpx.HTTPStatusError as e:
                last_error = e
                if e.response.status_code in [429, 500, 502, 503, 504]:
                    wait = (2 ** attempt) + random.uniform(0, 1)
                    logger.warning(f"Vision API {e.response.status_code} retry {attempt + 1}/{max_retries} in {wait:.1f}s")
                    await asyncio.sleep(wait)
                else:
                    raise
            except (httpx.NetworkError, httpx.TimeoutException) as e:
                last_error = e
                wait = (2 ** attempt) + random.uniform(0, 1)
                logger.warning(f"Vision network error retry {attempt + 1}/{max_retries} in {wait:.1f}s: {e}")
                await asyncio.sleep(wait)
        raise last_error

    async def describe(self, screenshot_b64: str, task_context: str = "") -> str:
        """Screenshot describe করো (with retry)"""
        prompt = f"""এই screenshot টা দেখো এবং বাংলায় describe করো:

১. এখন কোন application/window খোলা আছে?
২. Screen-এ কী কী UI elements দেখা যাচ্ছে (buttons, text, inputs)?
৩. কোনো error বা warning message আছে?
৪. Current state কী?

{f"Context: {task_context}" if task_context else ""}

JSON format-এ দাও:
{{
  "active_app": "...",
  "ui_elements": ["..."],
  "errors": ["..."],
  "current_state": "...",
  "description": "..."
}}"""

        try:
            data = await self._post_with_retry({
                "model": self.model,
                "messages": [{
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{screenshot_b64}"}
                        },
                        {"type": "text", "text": prompt}
                    ]
                }],
                "max_tokens": 500
            })
            content = data["choices"][0]["message"]["content"]
            logger.debug("Screen described successfully")
            return content
        except httpx.HTTPStatusError as e:
            logger.error(f"Vision API HTTP error {e.response.status_code}: {e}")
            return f"Vision API error: {e.response.status_code}"
        except Exception as e:
            logger.error(f"Vision describe failed: {e}")
            return f"Screen description unavailable: {e}"

    async def verify_action(self, before_b64: str, after_b64: str, expected: str) -> dict:
        """Before/after screenshot compare করো (with retry)"""
        prompt = f"""দুটো screenshot দেখো।

আমি expect করেছিলাম: "{expected}"

BEFORE screenshot (action নেওয়ার আগে):
AFTER screenshot (action নেওয়ার পরে):

JSON format-এ বলো:
{{
  "success": true/false,
  "what_changed": "কী পরিবর্তন হয়েছে",
  "expected_met": true/false,
  "error_detected": "কোনো error থাকলে",
  "next_suggestion": "যদি fail হয়, পরের step কী হওয়া উচিত"
}}"""

        try:
            data = await self._post_with_retry({
                "model": self.model,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{before_b64}"}},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{after_b64}"}},
                        {"type": "text", "text": prompt}
                    ]
                }],
                "max_tokens": 300
            })
            text = data["choices"][0]["message"]["content"]
            try:
                text = re.sub(r"```json|```", "", text).strip()
                result = json.loads(text)
                logger.debug(f"Verify result: success={result.get('success')}")
                return result
            except json.JSONDecodeError:
                logger.warning("Verify response was not valid JSON")
                return {"success": False, "error": text, "expected_met": False}
        except httpx.HTTPStatusError as e:
            logger.error(f"Vision verify HTTP error {e.response.status_code}: {e}")
            return {"success": False, "error": f"HTTP {e.response.status_code}", "expected_met": False}
        except Exception as e:
            logger.error(f"Vision verify failed: {e}")
            return {"success": False, "error": str(e), "expected_met": False}
