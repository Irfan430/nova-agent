"""
NOVA Reasoner
LLM call করে পরের action decide করে
Includes: context compression, model routing, task decomposition
"""
import json
import os
import random
import re
import asyncio
import httpx
import yaml
from pathlib import Path
from dotenv import load_dotenv
from loguru import logger
from tracking.cost import CostTracker


load_dotenv()


# Model routing rules — task type → best model
MODEL_ROUTES = {
    "code":    "coder",
    "python":  "coder",
    "script":  "coder",
    "browse":  "planner",
    "search":  "planner",
    "web":     "planner",
    "url":     "planner",
    "analyze": "planner",
    "plan":    "planner",
    "complex": "planner",
    "vision":  "vision",
    "screen":  "vision",
    "image":   "vision",
}


_OLLAMA_CALL_LOCK = asyncio.Lock()

OPENROUTER_MODEL_ALIASES = {
    "google/gemini-2.0-flash-lite": "google/gemini-2.5-flash-lite",
    "google/gemini-2.0-flash": "google/gemini-2.5-flash",
    "qwen/qwen2.5-coder-7b-instruct": "qwen/qwen-2.5-coder-7b-instruct",
}


class Reasoner:

    COMPRESS_THRESHOLD = 20  # history > N turns → compress

    def __init__(self, cost_tracker: CostTracker):
        config = yaml.safe_load(open("config.yaml"))
        self.models = config["models"]
        self.ollama = config.get("ollama", {})
        self.api_key = os.getenv("OPENROUTER_API_KEY")
        self.base_url = config["openrouter"]["base_url"]
        self.cost = cost_tracker
        self._compressed_history: str = ""

    def _is_local_model(self, model: str) -> bool:
        return str(model).startswith("ollama:")

    def _local_model_name(self, model: str) -> str:
        return str(model).split(":", 1)[1] if self._is_local_model(model) else str(model)

    def _load_prompt(self, path: str, **kwargs) -> str:
        full_path = Path("prompts") / path
        if full_path.exists():
            text = full_path.read_text(encoding="utf-8")
            for k, v in kwargs.items():
                text = text.replace(f"{{{k}}}", str(v))
            return text
        return ""

    def _extract_json(self, text: str) -> str:
        """deepseek-r1 এর <think> tag এবং markdown code block সরাও"""
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
        text = re.sub(r"```json|```", "", text)
        return text.strip()

    def _route_model(self, task_description: str) -> str:
        """Task description দেখে best model select করো"""
        desc_lower = task_description.lower()
        for keyword, model_key in MODEL_ROUTES.items():
            if keyword in desc_lower:
                model = self._normalize_model_name(self.models.get(model_key, self.models["planner"]))
                logger.debug(f"Model routed: '{keyword}' → {model}")
                return model
        return self._normalize_model_name(self.models["planner"])

    def _normalize_model_name(self, model: str) -> str:
        return OPENROUTER_MODEL_ALIASES.get(str(model), str(model))

    def _fallback_plan(self, goal: str, execution_mode: str = "agent") -> list[dict]:
        text = goal.lower()
        query_match = re.search(
            r"search(?:\s+for)?\s+['\"]?(.+?)['\"]?(?=,| then\b| and then\b| and\b|$)",
            goal,
            re.I,
        )
        query = query_match.group(1).strip() if query_match else ""
        result_match = re.search(r"(\d+)(?:st|nd|rd|th)? result", text)
        result_index = int(result_match.group(1)) if result_match else None

        if "youtube" in text and query and ("play" in text or "result" in text):
            steps = [
                {"step": 1, "description": "Navigate to YouTube", "tool_hint": "browser_tool", "expected_result": "YouTube homepage is loaded."},
                {"step": 2, "description": f"Type '{query}' into the search bar", "tool_hint": "browser_tool", "expected_result": f"The text '{query}' is visible in the search bar."},
                {"step": 3, "description": "Press Enter to submit the search", "tool_hint": "browser_tool", "expected_result": f"The search results page for '{query}' is displayed."},
            ]
            if result_index:
                steps.append(
                    {"step": 4, "description": f"Click the {result_index} video result", "tool_hint": "browser_tool", "expected_result": f"The {result_index} video result is opened and playback starts."}
                )
            return steps

        if "youtube" in text:
            return [{"step": 1, "description": goal, "tool_hint": "browser_tool", "expected_result": "Browser goal completed."}]

        if execution_mode in {"conversation", "direct_command"}:
            return [{"step": 1, "description": goal, "tool_hint": "bash", "expected_result": "Goal completed"}]

        return [{"step": 1, "description": goal, "tool_hint": "browser_tool" if any(word in text for word in ["browser", "youtube", "site", "web"]) else "bash", "expected_result": "Goal completed"}]

    # Token budget per action type — প্রয়োজনের বেশি দেওয়া মানে টাকা নষ্ট
    _TOKEN_BUDGET = {
        "decompose":    1200,
        "decide_action": 450,
        "verify":        400,
        "replan":        320,
        "compress":      350,
        "answer":        320,
        "general":       600,
    }

    async def _call(self, model: str, messages: list, action_type: str = "general",
                    max_retries: int = 3, max_tokens: int = 0) -> str:
        # action_type অনুযায়ী বাজেট নির্ধারণ — override 0 মানে auto
        if max_tokens == 0:
            max_tokens = self._TOKEN_BUDGET.get(action_type, 800)
        if self._is_local_model(model):
            return await self._call_ollama(model, messages, action_type=action_type, max_retries=max_retries, max_tokens=max_tokens)
        return await self._call_openrouter(model, messages, action_type=action_type, max_retries=max_retries, max_tokens=max_tokens)

    async def _call_openrouter(self, model: str, messages: list, action_type: str = "general",
                               max_retries: int = 3, max_tokens: int = 0) -> str:
        """OpenRouter API call with exponential backoff retry"""
        model = self._normalize_model_name(model)
        logger.debug(f"LLM call: {model} [{action_type}]")
        last_error: Exception = RuntimeError("No attempts made")

        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=90) as client:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {self.api_key}",
                            "Content-Type": "application/json",
                            "HTTP-Referer": "https://nova-agent.local",
                            "X-Title": "NOVA Agent"
                        },
                        json={
                            "model": model,
                            "messages": messages,
                            "max_tokens": max_tokens,
                            "temperature": 0.1
                        }
                    )
                    resp.raise_for_status()
                    data = resp.json()

                    # Cost tracking
                    usage = data.get("usage", {})
                    self.cost.log(
                        model=model,
                        input_tokens=usage.get("prompt_tokens", 0),
                        output_tokens=usage.get("completion_tokens", 0),
                        action_type=action_type
                    )

                    content = data["choices"][0]["message"]["content"]
                    logger.debug(f"LLM response ({len(content)} chars)")
                    return content

            except httpx.HTTPStatusError as e:
                last_error = e
                if e.response.status_code == 400:
                    body = e.response.text[:500]
                    if "not a valid model ID" in body:
                        fallback_model = OPENROUTER_MODEL_ALIASES.get(model)
                        if fallback_model and fallback_model != model:
                            logger.warning(f"Model {model} invalid on OpenRouter, retrying with {fallback_model}")
                            return await self._call_openrouter(
                                fallback_model,
                                messages,
                                action_type=action_type,
                                max_retries=max_retries,
                                max_tokens=max_tokens,
                            )
                if e.response.status_code in [429, 500, 502, 503, 504]:
                    wait = (2 ** attempt) + random.uniform(0, 1)
                    logger.warning(
                        f"API {e.response.status_code} [{action_type}] retry {attempt + 1}/{max_retries} "
                        f"in {wait:.1f}s"
                    )
                    await asyncio.sleep(wait)
                else:
                    logger.error(f"API error {e.response.status_code}: {e.response.text[:200]}")
                    raise

            except (httpx.NetworkError, httpx.TimeoutException) as e:
                last_error = e
                wait = (2 ** attempt) + random.uniform(0, 1)
                logger.warning(
                    f"Network error [{action_type}] retry {attempt + 1}/{max_retries} "
                    f"in {wait:.1f}s: {e}"
                )
                await asyncio.sleep(wait)

        logger.error(f"API call failed after {max_retries} retries: {last_error}")
        raise last_error

    async def _call_ollama(self, model: str, messages: list, action_type: str = "general",
                           max_retries: int = 3, max_tokens: int = 0) -> str:
        local_model = self._local_model_name(model)
        base_url = self.ollama.get("base_url", "http://127.0.0.1:11434").rstrip("/")
        keep_alive = self.ollama.get("keep_alive", "24h")
        logger.debug(f"Local LLM call: {local_model} [{action_type}]")
        last_error: Exception = RuntimeError("No local attempts made")
        for attempt in range(max_retries):
            try:
                async with _OLLAMA_CALL_LOCK:
                    async with httpx.AsyncClient(timeout=300) as client:
                        resp = await client.post(
                            f"{base_url}/api/chat",
                            json={
                                "model": local_model,
                                "messages": messages,
                                "stream": False,
                                "keep_alive": keep_alive,
                                "options": {
                                    "temperature": 0.0,
                                    "num_predict": max_tokens,
                                    "num_ctx": 1024,
                                    "num_gpu": 0,
                                },
                            },
                        )
                        resp.raise_for_status()
                        data = resp.json()
                        message = data.get("message", {}) or {}
                        content = message.get("content", "")
                        logger.debug(f"Local LLM response ({len(content)} chars)")
                        return content
            except (httpx.HTTPError, httpx.NetworkError, httpx.TimeoutException) as e:
                last_error = e
                wait = (2 ** attempt) + random.uniform(0, 1)
                logger.warning(
                    f"Local LLM error [{action_type}] retry {attempt + 1}/{max_retries} in {wait:.1f}s: {e}"
                )
                await asyncio.sleep(wait)
        fallback_model = self.ollama.get("fallback_openrouter_model", "").strip()
        if fallback_model:
            logger.warning(f"Local model {local_model} unavailable, falling back to {fallback_model}")
            return await self._call_openrouter(
                fallback_model,
                messages,
                action_type=action_type,
                max_retries=max_retries,
                max_tokens=max_tokens,
            )
        logger.error(f"Local LLM call failed after {max_retries} retries: {last_error}")
        raise last_error

    async def compress_history(self, history: str, goal: str) -> str:
        """Long history → short summary (context compression)"""
        logger.info("Compressing history context...")
        compress_prompt = self._load_prompt(
            "phases/compress.txt",
            history=history,
            goal=goal
        )
        if not compress_prompt:
            compress_prompt = f"Summarize this conversation history concisely:\n{history}"

        summary = await self._call(
            self.models["planner"],
            [{"role": "user", "content": compress_prompt}],
            action_type="compress",
            max_tokens=500
        )
        self._compressed_history = summary
        logger.info(f"History compressed: {len(history)} → {len(summary)} chars")
        return summary

    async def decompose_goal(self, goal: str, similar_patterns: list = None,
                             execution_mode: str = "agent", conversation_context: str = "",
                             tool_catalog: str = "") -> list:
        """Goal → sequential steps with enhanced decomposition"""
        logger.info(f"Decomposing goal: {goal}")
        system = self._load_prompt("system/main.txt")

        # Inject similar past patterns if available
        pattern_context = ""
        if similar_patterns:
            pattern_context = "\nআগে এরকম কাজ করেছি:\n"
            for p in similar_patterns[:2]:
                status = "সফল" if p.get("success") else "ব্যর্থ"
                steps_summary = ", ".join(
                    s.get("description", "")[:24] for s in p.get("steps", [])[:2]
                )
                pattern_context += f'- Goal: "{p.get("goal", "")}" → [{steps_summary}] ({status})\n'

        # Try dedicated decompose prompt first
        mode_guidance = {
            "direct_command": "টার্মিনাল UI খোলার মতো ধাপ দিও না। সম্ভব হলে direct bash/file/system tool use করো।",
            "research": "Browser + web oriented steps দাও।",
            "ui_automation": "স্ক্রিন/কম্পিউটার/browser steps অগ্রাধিকার দাও।",
            "code": "repo/code/tool oriented steps দাও।",
            "conversation": "যদি সম্ভব হয় concise answer-oriented steps দাও।",
        }.get(execution_mode, "Unspecified mode.")

        decompose_prompt = self._load_prompt(
            "phases/decompose.txt",
            goal=goal,
            pattern_context=pattern_context or "কোনো আগের অভিজ্ঞতা নেই।"
        )
        if tool_catalog:
            decompose_prompt = f"{decompose_prompt}\n\nAvailable tools:\n{tool_catalog}" if decompose_prompt else decompose_prompt
        if conversation_context and decompose_prompt:
            decompose_prompt = f"{decompose_prompt}\n\nRecent conversation:\n{conversation_context}"

        if not decompose_prompt:
            decompose_prompt = f"""এই goal-টাকে sequential steps-এ ভাঙো:
Goal: {goal}
Mode: {execution_mode}
Mode guidance: {mode_guidance}
Available tools:
{tool_catalog or "No tool catalog provided."}
Recent conversation:
{conversation_context or "No recent conversation."}
{pattern_context}

JSON array return করো:
[
  {{"step": 1, "description": "...", "tool_hint": "computer/browser/bash/file/system/git/reveng", "expected_result": "..."}}
]"""

        # Route to best model for this goal
        model = self._route_model(goal)

        response = await self._call(
            model,
            [
                {"role": "system", "content": system},
                {"role": "user", "content": decompose_prompt}
            ],
            action_type="decompose"
        )

        try:
            text = self._extract_json(response)
            match = re.search(r'\[.*\]', text, re.DOTALL)
            if match:
                text = match.group(0)
            steps = json.loads(text)
            logger.info(f"Decomposed into {len(steps)} steps")
            return steps
        except Exception as e:
            logger.warning(f"JSON parse failed for decompose: {e}. Using deterministic fallback planner.")
            return self._fallback_plan(goal, execution_mode=execution_mode)

    async def decide_action(self, goal: str, step: dict, screen_state: str,
                            history: str, similar_patterns: str = "", tool_catalog: str = "") -> dict:
        """পরের action কী decide করো — with context compression"""
        # system prompt শুধু rules টুকু দাও (main.txt বড়, token বেশি লাগে)
        system = self._load_prompt("system/rules.txt") or "You are NOVA, an autonomous agent."

        # screen_state trim — বেশি text পাঠানো টোকেন নষ্ট (BROWSER hint + URL + title সহ ~650 দরকার)
        if len(screen_state) > 650:
            screen_state = screen_state[:650] + "…"

        # History compress if too long
        history_lines = history.count('\n') + 1 if history else 0
        if history_lines > self.COMPRESS_THRESHOLD and self._compressed_history:
            recent_lines = '\n'.join(history.split('\n')[-5:])
            history = f"[সংক্ষেপ]\n{self._compressed_history}\n[সাম্প্রতিক]\n{recent_lines}"

        think_prompt = self._load_prompt(
            "phases/think.txt",
            goal=goal,
            current_step=step.get("description", ""),
            screen_state=screen_state,
            history=history,
            similar_patterns=similar_patterns or "নেই।"
        )
        if tool_catalog:
            think_prompt = f"{think_prompt}\n\nTools:\n{tool_catalog}" if think_prompt else think_prompt

        if not think_prompt:
            think_prompt = f"""Goal: {goal}
Step: {step.get('description', '')}
Screen: {screen_state}
History: {history}

JSON action:
{{"tool":"...","function":"...","params":{{}},"expected_result":"...","confidence":"high|medium|low","reasoning":"..."}}"""

        response = await self._call(
            self.models["planner"],
            [
                {"role": "system", "content": system},
                {"role": "user", "content": think_prompt}
            ],
            action_type="decide_action"
        )

        try:
            text = self._extract_json(response)
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if match:
                text = match.group(0)
            action = json.loads(text)
            logger.debug(f"Decided action: {action.get('tool')}.{action.get('function')}()")
            return action
        except Exception as e:
            logger.warning(f"JSON parse failed for action: {e}. Using screenshot fallback.")
            return {
                "tool": "computer_tool",
                "function": "screenshot",
                "params": {},
                "expected_result": "screen দেখব",
                "confidence": "low",
                "reasoning": "JSON parse failed, taking screenshot"
            }

    async def replan(self, original_step: dict, error: str, context: str) -> dict:
        """Error দেখে নতুন approach ঠিক করো"""
        logger.info(f"Replanning after error: {error[:100]}")
        system = self._load_prompt("system/rules.txt") or "You are NOVA, an autonomous agent."
        if len(context) > 400:
            context = context[-400:]
        replan_prompt = self._load_prompt(
            "phases/replan.txt",
            original_step=original_step.get("description", ""),
            error=error,
            context=context
        )

        if not replan_prompt:
            replan_prompt = f"""
Original step: {original_step.get('description', '')}
Error হয়েছে: {error}
Context: {context}

নতুন approach দাও JSON-এ:
{{
  "step": 1,
  "description": "নতুন approach",
  "tool_hint": "bash/browser/computer/git/reveng"
}}"""

        response = await self._call(
            self.models["planner"],
            [
                {"role": "system", "content": system},
                {"role": "user", "content": replan_prompt}
            ],
            action_type="replan"
        )

        try:
            text = self._extract_json(response)
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if match:
                text = match.group(0)
            new_step = json.loads(text)
            logger.info(f"Replanned: {new_step.get('description', '')[:80]}")
            return new_step
        except Exception as e:
            logger.warning(f"JSON parse failed for replan: {e}")
            return {**original_step, "description": f"Retry: {original_step.get('description', '')}"}

    async def answer_question(self, question: str, conversation_context: str = "") -> dict:
        system = (
            "You are NOVA, IRFAN's personal assistant. "
            "Reply briefly. Use simple English internally. "
            "Return valid JSON only."
        )
        prompt = f"""Question: {question}
Context: {conversation_context or "None"}

Return exactly this JSON format:
{{"answer":"short direct answer","confidence":"high|medium|low","needs_web":false,"reasoning":"short reason"}}"""

        response = await self._call(
            self.models["planner"],
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            action_type="answer",
            max_tokens=160,
        )
        try:
            text = self._extract_json(response)
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if match:
                text = match.group(0)
            data = json.loads(text)
            return {
                "answer": str(data.get("answer", "")).strip(),
                "confidence": str(data.get("confidence", "medium")).strip().lower(),
                "needs_web": bool(data.get("needs_web", False)),
                "reasoning": str(data.get("reasoning", "")).strip(),
            }
        except Exception:
            answer = self._extract_json(response).strip()
            return {
                "answer": answer[:1200],
                "confidence": "medium",
                "needs_web": False,
                "reasoning": "fallback parse",
            }
