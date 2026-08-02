"""Voice Pipeline main loop — wake word → STT → nova-core → TTS."""

import asyncio
import json
import logging
import signal
import sys
from typing import Optional

import websockets

from nova_voice.wake_word import WakeWordDetector
from nova_voice.stt import SpeechToText
from nova_voice.tts import TextToSpeech

logger = logging.getLogger(__name__)

# Import nova-core settings if available; otherwise fall back to sensible defaults.
try:
    from nova_core.config import settings
except ImportError:
    logger.warning(
        "nova_core.config not available; using default settings. "
        "Install nova-core in the same environment for full integration."
    )

    class _FallbackSettings:  # pragma: no cover
        """Minimal fallback settings when nova-core is not installed."""

        core_port: int = 8765
        porcupine_key: str = ""
        debug: bool = False

    settings = _FallbackSettings()  # type: ignore[assignment]


class VoicePipeline:
    """Main voice pipeline orchestrator.

    The pipeline runs continuously:

    1. **Wake-word detection** — blocks until the user says the wake word.
    2. **Acknowledgment** — plays a brief "Yes?" tone to confirm listening.
    3. **Speech recording** — records audio until silence is detected.
    4. **Transcription** — converts the recorded audio to text using Whisper.
    5. **Intent delivery** — sends the transcribed text to nova-core via WebSocket.
    6. **Response playback** — speaks the nova-core reply using Kokoro TTS.

    The WebSocket connection to nova-core is persistent and auto-reconnecting.
    """

    def __init__(
        self,
        core_ws_url: Optional[str] = None,
        porcupine_key: Optional[str] = None,
    ) -> None:
        """Initialize the voice pipeline components.

        Args:
            core_ws_url: WebSocket URL for nova-core. Defaults to
                ``ws://localhost:{settings.core_port}/ws/voice``.
            porcupine_key: Picovoice access key. Defaults to
                ``settings.porcupine_key``.
        """
        self._porcupine_key: str = porcupine_key or str(getattr(settings, "porcupine_key", ""))
        self._core_ws_url: str = core_ws_url or (
            f"ws://localhost:{getattr(settings, 'core_port', 8765)}/ws/voice"
        )

        self.wake_word: WakeWordDetector = WakeWordDetector(
            access_key=self._porcupine_key,
            keywords=getattr(settings, "wake_words", None),
        )
        self.stt: SpeechToText = SpeechToText()
        self.tts: TextToSpeech = TextToSpeech()

        self._running: bool = False
        self._shutdown_event: asyncio.Event = asyncio.Event()

    async def run(self) -> None:
        """Run the main voice pipeline loop.

        This method connects to nova-core and loops forever (or until a
        termination signal is received). It automatically reconnects on
        transient WebSocket or network errors.
        """
        self._running = True
        logger.info(
            "[NOVA Voice] Pipeline starting — core=%s",
            self._core_ws_url,
        )

        while self._running and not self._shutdown_event.is_set():
            try:
                async with websockets.connect(
                    self._core_ws_url,
                    ping_interval=20,
                    ping_timeout=10,
                ) as ws:
                    logger.info("[NOVA Voice] Connected to nova-core.")
                    await self._loop(ws)
            except websockets.exceptions.ConnectionClosed:
                logger.warning(
                    "[NOVA Voice] WebSocket closed; reconnecting in 2s..."
                )
                await asyncio.sleep(2)
            except OSError as exc:
                logger.error(
                    "[NOVA Voice] Network error: %s; reconnecting in 5s...", exc
                )
                await asyncio.sleep(5)
            except Exception as exc:
                logger.exception(
                    "[NOVA Voice] Unexpected error in pipeline: %s", exc
                )
                await asyncio.sleep(5)

        logger.info("[NOVA Voice] Pipeline stopped.")

    async def _loop(self, ws: websockets.WebSocketClientProtocol) -> None:
        """Inner loop: wake word → STT → send → receive → TTS."""
        while self._running and not self._shutdown_event.is_set():
            try:
                # Wait for wake word (blocking I/O offloaded to executor)
                keyword_idx = await asyncio.get_event_loop().run_in_executor(
                    None, self.wake_word.listen
                )
            except Exception as exc:
                logger.warning("Wake-word listen error: %s", exc)
                await asyncio.sleep(0.5)
                continue

            if keyword_idx < 0:
                continue

            logger.info("[NOVA Voice] Wake word triggered (idx=%d).", keyword_idx)

            # Play acknowledgment tone
            await self._acknowledge()

            # Record utterance
            try:
                audio = await asyncio.get_event_loop().run_in_executor(
                    None, self.stt.record_utterance
                )
            except Exception as exc:
                logger.error("[NOVA Voice] Recording error: %s", exc)
                await self._say("Sorry, I didn't catch that.")
                continue

            # Transcribe
            try:
                text = await asyncio.get_event_loop().run_in_executor(
                    None, self.stt.transcribe, audio
                )
            except Exception as exc:
                logger.error("[NOVA Voice] Transcription error: %s", exc)
                await self._say("Sorry, I couldn't understand that.")
                continue

            text = text.strip()
            if not text:
                logger.info("[NOVA Voice] Empty transcription; ignoring.")
                continue

            logger.info("[NOVA Voice] Heard: %s", text)

            # Send to nova-core
            try:
                await ws.send(
                    json.dumps(
                        {
                            "type": "voice_intent",
                            "text": text,
                            "source": "voice",
                        }
                    )
                )
            except Exception as exc:
                logger.error("[NOVA Voice] Failed to send intent: %s", exc)
                await self._say("Sorry, I couldn't reach the core system.")
                continue

            # Receive response
            try:
                raw_response = await asyncio.wait_for(
                    ws.recv(),
                    timeout=30.0,
                )
            except asyncio.TimeoutError:
                logger.warning("[NOVA Voice] Response timeout from nova-core.")
                await self._say("Sorry, the response took too long.")
                continue
            except Exception as exc:
                logger.error("[NOVA Voice] Error receiving response: %s", exc)
                await self._say("Sorry, I lost the connection.")
                continue

            try:
                data = json.loads(raw_response)
            except json.JSONDecodeError as exc:
                logger.error("[NOVA Voice] Invalid JSON from core: %s", exc)
                continue

            # Speak the response
            speak_text = data.get("speak") or data.get("voice_response")
            if speak_text:
                await self._say(speak_text)
            else:
                display_text = data.get("display") or data.get("response")
                if display_text:
                    logger.info("[NOVA Voice] Response (no speech): %s", display_text)

    async def _acknowledge(self) -> None:
        """Play a brief acknowledgment sound to confirm wake-word activation."""
        try:
            await self.tts.speak_async("Yes?")
        except Exception as exc:
            logger.debug("Acknowledgment TTS failed: %s", exc)

    async def _say(self, text: str) -> None:
        """Speak the given text asynchronously, swallowing errors gracefully."""
        try:
            await self.tts.speak_async(text)
        except Exception as exc:
            logger.error("TTS playback error: %s", exc)

    def stop(self) -> None:
        """Signal the pipeline to stop after the current iteration."""
        self._running = False
        self._shutdown_event.set()
        logger.info("[NOVA Voice] Stop signal received.")

    def cleanup(self) -> None:
        """Release all hardware resources (microphone, audio streams, TTS)."""
        try:
            self.wake_word.cleanup()
        except Exception as exc:
            logger.debug("Wake-word cleanup error: %s", exc)

        try:
            self.stt.cleanup()
        except Exception as exc:
            logger.debug("STT cleanup error: %s", exc)

        logger.info("[NOVA Voice] Resources cleaned up.")

    def _on_signal(self, signum: int, frame: Optional[object]) -> None:
        """POSIX signal handler for graceful shutdown."""
        logger.info(
            "[NOVA Voice] Received signal %d; shutting down...", signum
        )
        self.stop()

    def install_signal_handlers(self) -> None:
        """Install SIGINT and SIGTERM handlers for graceful shutdown."""
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, self._on_signal)


def _setup_logging() -> None:
    """Configure stderr logging with NOVA-style formatting."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%H:%M:%S",
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO if not settings.debug else logging.DEBUG)


async def main() -> None:
    """Async entry point for the voice pipeline."""
    _setup_logging()

    pipeline = VoicePipeline()
    pipeline.install_signal_handlers()

    try:
        await pipeline.run()
    finally:
        pipeline.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
