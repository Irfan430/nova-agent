"""
NOVA Voice STT
Whisper দিয়ে Bengali speech to text
"""
import asyncio
import io
import numpy as np
import sounddevice as sd
import yaml
from loguru import logger


class STT:

    def __init__(self):
        config = yaml.safe_load(open("config.yaml"))
        self.model_size = config["voice"]["stt_model"]
        self.language = config["voice"]["language"]
        self.wake_word = config["voice"]["wake_word"]
        self._model = None
        self._listening = False

    def _load_model(self):
        if not self._model:
            try:
                import whisper
                logger.info(f"Loading Whisper {self.model_size}...")
                self._model = whisper.load_model(self.model_size)
                logger.info("Whisper ready")
            except ImportError as e:
                raise RuntimeError(f"openai-whisper not installed: {e}") from e

    async def listen_once(self, duration: int = 5, sample_rate: int = 16000) -> str:
        """একবার শোনো, text return করো"""
        self._load_model()
        logger.debug(f"Listening for {duration}s...")
        loop = asyncio.get_event_loop()

        def record():
            audio = sd.rec(
                int(duration * sample_rate),
                samplerate=sample_rate,
                channels=1,
                dtype="float32"
            )
            sd.wait()
            return audio.flatten()

        try:
            audio = await loop.run_in_executor(None, record)
        except Exception as e:
            logger.error(f"Audio recording failed: {e}")
            return ""

        def transcribe():
            result = self._model.transcribe(
                audio,
                language=self.language,
                task="transcribe",
                fp16=False
            )
            return result["text"].strip()

        try:
            text = await loop.run_in_executor(None, transcribe)
            logger.debug(f"Heard: {text}")
            return text
        except Exception as e:
            logger.error(f"Transcription failed: {e}")
            return ""

    async def listen_for_wake_word(self, callback) -> None:
        """Wake word শুনতে থাকো, শুনলে callback call করো"""
        self._load_model()
        self._listening = True
        logger.info(f"Waiting for wake word: '{self.wake_word}'")

        while self._listening:
            text = await self.listen_once(duration=3)
            if text and self.wake_word.lower() in text.lower():
                logger.info("Wake word detected!")
                command = await self.listen_once(duration=8)
                if command:
                    try:
                        await callback(command)
                    except Exception as e:
                        logger.error(f"Wake word callback failed: {e}")

    def stop(self):
        self._listening = False
        logger.info("STT stopped")
