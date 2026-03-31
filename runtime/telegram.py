from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Optional

import httpx
from loguru import logger


class TelegramBridge:
    def __init__(
        self,
        bot_token: str,
        allowed_user_id: str,
        on_message: Callable[[str], Awaitable[None]],
    ):
        self.bot_token = bot_token.strip()
        self.allowed_user_id = str(allowed_user_id).strip()
        self.on_message = on_message
        self._offset = 0
        self._running = False

    @property
    def enabled(self) -> bool:
        return bool(self.bot_token and self.allowed_user_id)

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}"

    async def send_message(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                await client.post(
                    f"{self.base_url}/sendMessage",
                    json={
                        "chat_id": self.allowed_user_id,
                        "text": text[:4000],
                    },
                )
        except Exception as exc:
            logger.warning(f"Telegram send failed: {exc}")

    async def poll_forever(self) -> None:
        if not self.enabled:
            return
        self._running = True
        while self._running:
            try:
                async with httpx.AsyncClient(timeout=35) as client:
                    resp = await client.get(
                        f"{self.base_url}/getUpdates",
                        params={"timeout": 30, "offset": self._offset},
                    )
                    data = resp.json()
                    for update in data.get("result", []):
                        self._offset = max(self._offset, update["update_id"] + 1)
                        message = update.get("message") or {}
                        chat_id = str((message.get("chat") or {}).get("id", ""))
                        text = (message.get("text") or "").strip()
                        if chat_id != self.allowed_user_id or not text:
                            continue
                        try:
                            await self.on_message(text)
                        except Exception as exc:
                            logger.warning(f"Telegram on_message failed: {exc}")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"Telegram polling failed: {exc}")
                await asyncio.sleep(3)

    def stop(self) -> None:
        self._running = False
