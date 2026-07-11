"""Text-to-Speech using Kokoro ONNX (fast, natural, CPU-friendly)."""

import asyncio
import logging
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

try:
    import sounddevice as sd
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "sounddevice is required for TTS playback. "
        "Install it with: pip install sounddevice"
    ) from exc

try:
    from kokoro_onnx import Kokoro
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "kokoro-onnx is required for TTS. "
        "Install it with: pip install kokoro-onnx"
    ) from exc


class TextToSpeech:
    """Kokoro 82M — fast, natural sounding, runs on CPU.

    Args:
        model_path: Path to the Kokoro ONNX model file.
            Defaults to ``"kokoro-v0_19.onnx"``.
        voices_path: Path to the voices binary file.
            Defaults to ``"voices.bin"``.
        voice: Voice identifier to use for synthesis.
            Defaults to ``"af_nova"`` (American female, natural tone).
        sample_rate: Output sample rate in Hz. Defaults to ``24000``.
    """

    SAMPLE_RATE: int = 24000
    DEFAULT_VOICE: str = "af_nova"
    DEFAULT_MODEL: str = "kokoro-v0_19.onnx"
    DEFAULT_VOICES: str = "voices.bin"

    def __init__(
        self,
        model_path: str = DEFAULT_MODEL,
        voices_path: str = DEFAULT_VOICES,
        voice: str = DEFAULT_VOICE,
        sample_rate: int = SAMPLE_RATE,
    ) -> None:
        """Load the Kokoro ONNX model and voice pack."""
        logger.info(
            "Loading Kokoro TTS (model=%s, voices=%s, voice=%s)...",
            model_path,
            voices_path,
            voice,
        )
        self.kokoro: Kokoro = Kokoro(model_path, voices_path)
        self.voice: str = voice
        self.sample_rate: int = sample_rate
        logger.info("Kokoro TTS loaded successfully.")

    def speak(self, text: str, speed: float = 1.0) -> None:
        """Convert text to speech and play immediately (blocking).

        Args:
            text: The text to synthesize and speak.
            speed: Playback speed multiplier (default ``1.0``).
        """
        if not text or not text.strip():
            logger.debug(" speak() called with empty text; skipping.")
            return

        text = text.strip()
        logger.info("Speaking: %r", text[:80] + "..." if len(text) > 80 else text)

        samples: np.ndarray
        samples, _ = self.kokoro.create(
            text,
            voice=self.voice,
            speed=speed,
            lang="en-us",
        )

        # Ensure float32 for sounddevice
        if samples.dtype != np.float32:
            samples = samples.astype(np.float32)

        sd.play(samples, self.sample_rate, blocking=True)
        logger.debug("Playback finished.")

    async def speak_async(self, text: str, speed: float = 1.0) -> None:
        """Non-blocking version for use in async contexts.

        The actual synthesis and playback are offloaded to a thread-pool
        executor so the event loop remains unblocked.

        Args:
            text: The text to synthesize and speak.
            speed: Playback speed multiplier (default ``1.0``).
        """
        if not text or not text.strip():
            logger.debug("speak_async() called with empty text; skipping.")
            return

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.speak, text, speed)

    def synthesize(
        self,
        text: str,
        speed: float = 1.0,
    ) -> np.ndarray:
        """Generate audio samples without playing them.

        Args:
            text: The text to synthesize.
            speed: Playback speed multiplier.

        Returns:
            A 1-D float32 numpy array containing the audio samples.
        """
        if not text or not text.strip():
            return np.array([], dtype=np.float32)

        samples, _ = self.kokoro.create(
            text.strip(),
            voice=self.voice,
            speed=speed,
            lang="en-us",
        )

        if samples.dtype != np.float32:
            samples = samples.astype(np.float32)

        return samples

    def save(
        self,
        text: str,
        path: str,
        speed: float = 1.0,
    ) -> None:
        """Synthesize speech and save it to a WAV file.

        Args:
            text: The text to synthesize.
            path: Output ``.wav`` file path.
            speed: Playback speed multiplier.
        """
        import wave

        samples = self.synthesize(text, speed=speed)
        int_samples = (samples * 32767).astype(np.int16)

        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(int_samples.tobytes())

        logger.info("Saved TTS audio to %s", path)
