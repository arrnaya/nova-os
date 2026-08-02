"""Wake-word detection using Picovoice Porcupine."""

import logging
import struct
from pathlib import Path
from typing import List, Optional, Union

import pyaudio

logger = logging.getLogger(__name__)

try:
    import pvporcupine
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "pvporcupine is required for wake-word detection. "
        "Install it with: pip install pvporcupine"
    ) from exc


class WakeWordDetector:
    """Always-on wake-word detection using Picovoice Porcupine.

    The detector listens continuously on the default microphone and returns the
    index of the detected keyword when one is heard.

    Args:
        access_key: Picovoice Console access key (free tier available).
        keywords: List of built-in Porcupine keyword names to detect.
            Defaults to ``["porcupine", "computer"]``.
        keyword_paths: Optional list of paths to custom ``.ppn`` keyword files.
            If provided, these take precedence over *keywords*.
    """

    WAKE_WORDS: List[str] = ["porcupine", "computer", "jarvis"]
    SAMPLE_RATE: int = 16000
    CHANNELS: int = 1
    FORMAT: int = pyaudio.paInt16

    def __init__(
        self,
        access_key: str,
        keywords: Optional[List[str]] = None,
        keyword_paths: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        """Initialize the Porcupine engine and PyAudio."""
        if not access_key:
            raise ValueError("Picovoice access_key is required for wake-word detection.")

        resolved_keywords = keywords or self.WAKE_WORDS
        resolved_paths = [str(p) for p in (keyword_paths or []) if p]

        self.porcupine, self._keywords = self._create_porcupine(
            access_key, resolved_keywords, resolved_paths
        )
        self._keyword_paths = resolved_paths

        self.audio: pyaudio.PyAudio = pyaudio.PyAudio()
        self.stream: Optional[pyaudio.Stream] = None

        logger.info(
            "WakeWordDetector initialized (keywords=%s, sample_rate=%d, frame_length=%d)",
            self._keywords or self._keyword_paths,
            self.porcupine.sample_rate,
            self.porcupine.frame_length,
        )

    def _create_porcupine(
        self,
        access_key: str,
        keywords: List[str],
        keyword_paths: List[str],
    ) -> tuple[pvporcupine.Porcupine, List[str]]:
        """Create the Porcupine engine, falling back to built-ins if needed.

        Custom wake words like \"hey nova\" are not built-in Porcupine keywords.
        If the requested keywords fail and no custom ``.ppn`` files were
        supplied, we log a warning and fall back to the safe built-ins defined
        in ``WAKE_WORDS``.

        Returns:
            A tuple of (Porcupine engine, list of keywords actually in use).
        """
        try:
            if keyword_paths:
                return (
                    pvporcupine.create(
                        access_key=access_key,
                        keyword_paths=keyword_paths,
                    ),
                    keywords,
                )
            return (
                pvporcupine.create(
                    access_key=access_key,
                    keywords=keywords,
                ),
                keywords,
            )
        except Exception as exc:
            if keyword_paths:
                # Custom keyword files were provided; do not silently fall back.
                logger.error(
                    "Failed to create Porcupine engine with keyword_paths=%s: %s",
                    keyword_paths,
                    exc,
                )
                raise

            logger.warning(
                "Requested wake words %s are not available as built-in Porcupine keywords "
                "(custom words require .ppn keyword files). Falling back to %s. Error: %s",
                keywords,
                self.WAKE_WORDS,
                exc,
            )
            return (
                pvporcupine.create(
                    access_key=access_key,
                    keywords=self.WAKE_WORDS,
                ),
                list(self.WAKE_WORDS),
            )

    def start(self) -> None:
        """Open the microphone input stream.

        Idempotent — calling this multiple times is safe.
        """
        if self.stream is not None:
            return

        self.stream = self.audio.open(
            rate=self.porcupine.sample_rate,
            channels=self.CHANNELS,
            format=self.FORMAT,
            input=True,
            frames_per_buffer=self.porcupine.frame_length,
        )
        logger.debug("Audio stream started.")

    def listen(self) -> int:
        """Block until a wake word is detected.

        Returns:
            The index (0-based) of the detected keyword, or ``-1`` if
            the stream was closed or no keyword was detected in the
            current frame. Callers typically loop around this method.
        """
        if self.stream is None:
            self.start()

        assert self.stream is not None

        try:
            pcm = self.stream.read(
                self.porcupine.frame_length,
                exception_on_overflow=False,
            )
        except OSError as exc:
            logger.warning("Audio stream read error: %s", exc)
            return -1

        pcm_unpacked = struct.unpack_from(
            "h" * self.porcupine.frame_length, pcm
        )
        keyword_index = self.porcupine.process(pcm_unpacked)

        if keyword_index >= 0:
            logger.info("Wake word detected (index=%d).", keyword_index)

        return keyword_index

    def cleanup(self) -> None:
        """Release all audio and Porcupine resources.

        Safe to call multiple times; the detector cannot be reused after
        cleanup without constructing a new instance.
        """
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception as exc:  # pragma: no cover
                logger.debug("Error closing audio stream: %s", exc)
            self.stream = None

        try:
            self.audio.terminate()
        except Exception as exc:  # pragma: no cover
            logger.debug("Error terminating PyAudio: %s", exc)

        try:
            self.porcupine.delete()
        except Exception as exc:  # pragma: no cover
            logger.debug("Error deleting Porcupine engine: %s", exc)

        logger.info("WakeWordDetector resources released.")

    def __enter__(self) -> "WakeWordDetector":
        """Context-manager entry."""
        return self

    def __exit__(self, *args: object) -> None:
        """Context-manager exit — always calls :meth:`cleanup`."""
        self.cleanup()
