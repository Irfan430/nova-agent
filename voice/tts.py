"""
NOVA Voice TTS
edge-tts দিয়ে Bengali text to speech
"""
import asyncio
import tempfile
import os
import subprocess
import yaml
from loguru import logger


class TTS:

    def __init__(self):
        config = yaml.safe_load(open("config.yaml"))
        self.voice = config["voice"]["tts_voice"]
        self._queue = asyncio.Queue()
        self._playing = False
        self._play_lock = asyncio.Lock()

    def _pick_player(self) -> list[str] | None:
        candidates = [
            ["mpg123", "-q"],
            ["paplay"],
        ]
        for cmd in candidates:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                return cmd
        return None

    async def speak(self, text: str) -> None:
        """Text বলো"""
        try:
            import edge_tts
        except ImportError as e:
            logger.warning(f"TTS dependencies missing: {e}")
            return

        logger.debug(f"Speaking: {text[:60]}")
        tmp_path = None

        try:
            communicate = edge_tts.Communicate(text, self.voice)

            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                tmp_path = f.name

            await communicate.save(tmp_path)
            player = self._pick_player()
            if not player:
                logger.warning("No supported audio player found for TTS playback")
                return

            async with self._play_lock:
                proc = await asyncio.create_subprocess_exec(
                    *player,
                    tmp_path,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
        except Exception as e:
            logger.error(f"TTS speak failed: {e}")
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

    async def speak_async(self, text: str) -> None:
        """Queue-তে রাখো, background-এ বলবে"""
        await self._queue.put(text)
        if not self._playing:
            asyncio.ensure_future(self._process_queue())

    async def _process_queue(self):
        self._playing = True
        try:
            while not self._queue.empty():
                text = await self._queue.get()
                await self.speak(text)
                self._queue.task_done()
        finally:
            self._playing = False
