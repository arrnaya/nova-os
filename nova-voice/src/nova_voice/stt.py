"""Speech-to-Text using faster-whisper (local GPU via CUDA)."""

import logging
import tempfile
import wave
from pathlib import Path
from typing import Optional

import numpy as np
import pyaudio

logger = logging.getLogger(__name__)

try:
    from faster_whisper import WhisperModel
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "faster-whisper is required for STT. "
        "Install it with: pip install faster-whisper"
    ) from exc


class SpeechToText:
    """Local Whisper STT — runs on GPU via CUDA.

    Records audio from the default microphone until a period of silence
    is detected, then transcribes the utterance using OpenAI Whisper.

    Args:
        model_size: Whisper model size (e.g. ``"large-v3"``, ``"medium"``).
            Defaults to ``"large-v3"`` for maximum accuracy.
        device: Compute device — ``"cuda"`` (recommended), ``"cpu"``, or ``"auto"``.
        compute_type: Quantization type — ``"float16"``, ``"int8"``, etc.
    """

    SILENCE_THRESHOLD: int = 500
    SILENCE_DURATION: float = 1.5  # seconds of silence = end of utterance
    SAMPLE_RATE: int = 16000
    CHUNK_SIZE: int = 1024
    MAX_RECORD_SECONDS: float = 30.0

    def __init__(
        self,
        model_size: str = "large-v3",
        device: str = "cuda",
        compute_type: str = "float16",
    ) -> None:
        """Load the Whisper model and initialize PyAudio."""
        logger.info("Loading Whisper model '%s' on %s (%s)...", model_size, device, compute_type)
        self.model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
        )
        self.audio: pyaudio.PyAudio = pyaudio.PyAudio()
        self._model_size = model_size
        logger.info("Whisper model loaded successfully.")

    def record_utterance(self) -> np.ndarray:
        """Record audio from the microphone until silence is detected.

        Returns:
            Normalized 1-D float32 numpy array containing the recorded audio.
        """
        logger.info("Recording utterance...")

        stream = self.audio.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=self.SAMPLE_RATE,
            input=True,
            frames_per_buffer=self.CHUNK_SIZE,
        )

        frames: list[bytes] = []
        silent_chunks: int = 0
        silence_limit = int(self.SILENCE_DURATION * self.SAMPLE_RATE / self.CHUNK_SIZE)
        max_chunks = int(self.MAX_RECORD_SECONDS * self.SAMPLE_RATE / self.CHUNK_SIZE)

        try:
            while True:
                data = stream.read(self.CHUNK_SIZE, exception_on_overflow=False)
                frames.append(data)

                # Check for silence
                audio_data = np.frombuffer(data, dtype=np.int16)
                amplitude = int(np.abs(audio_data).mean())

                if amplitude < self.SILENCE_THRESHOLD:
                    silent_chunks += 1
                else:
                    silent_chunks = 0

                # Stop if silence detected for long enough and we have enough audio
                if silent_chunks > silence_limit and len(frames) > 20:
                    break

                # Hard stop after max duration
                if len(frames) >= max_chunks:
                    logger.warning("Max recording duration reached (%ss).", self.MAX_RECORD_SECONDS)
                    break
        finally:
            stream.stop_stream()
            stream.close()

        raw_audio = b"".join(frames)
        audio_array = np.frombuffer(raw_audio, dtype=np.int16).astype(np.float32) / 32768.0

        duration = len(audio_array) / self.SAMPLE_RATE
        logger.info("Recorded %.2f seconds of audio (%d samples).", duration, len(audio_array))

        return audio_array

    def transcribe(
        self,
        audio: np.ndarray,
        language: str = "en",
        beam_size: int = 5,
    ) -> str:
        """Transcribe audio to text using Whisper.

        Args:
            audio: Normalized float32 audio array.
            language: ISO language code (default ``"en"``).
            beam_size: Beam size for decoding (default ``5``).

        Returns:
            The transcribed text, stripped and joined into a single string.
        """
        logger.info("Transcribing audio (language=%s, beam_size=%d)...", language, beam_size)

        segments, info = self.model.transcribe(
            audio,
            language=language,
            beam_size=beam_size,
            vad_filter=True,
            condition_on_previous_text=True,
        )

        text = " ".join(segment.text.strip() for segment in segments)

        logger.info(
            "Transcription complete (language=%s, probability=%.2f, text=%r).",
            info.language,
            info.language_probability,
            text[:80] + "..." if len(text) > 80 else text,
        )

        return text

    def record_and_transcribe(
        self,
        language: str = "en",
        beam_size: int = 5,
    ) -> str:
        """Convenience method: record audio and transcribe it immediately.

        Returns:
            The transcribed text.
        """
        audio = self.record_utterance()
        return self.transcribe(audio, language=language, beam_size=beam_size)

    def save_audio(self, audio: np.ndarray, path: Optional[Path] = None) -> Path:
        """Save a recorded audio array to a 16-bit WAV file.

        Args:
            audio: Normalized float32 audio array.
            path: Destination path. If omitted, a temporary file is created.

        Returns:
            The path to the written WAV file.
        """
        if path is None:
            fd, path_str = tempfile.mkstemp(suffix=".wav")
            Path(fd).close() if hasattr(Path(fd), "close") else None
            path = Path(path_str)

        path = Path(path)
        int_audio = (audio * 32767).astype(np.int16)

        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.SAMPLE_RATE)
            wf.writeframes(int_audio.tobytes())

        logger.debug("Audio saved to %s", path)
        return path

    def cleanup(self) -> None:
        """Terminate the PyAudio interface."""
        try:
            self.audio.terminate()
        except Exception as exc:  # pragma: no cover
            logger.debug("Error terminating PyAudio: %s", exc)
        logger.info("SpeechToText resources released.")

    def __enter__(self) -> "SpeechToText":
        """Context-manager entry."""
        return self

    def __exit__(self, *args: object) -> None:
        """Context-manager exit — always calls :meth:`cleanup`."""
        self.cleanup()
