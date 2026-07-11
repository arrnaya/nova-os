"""NOVA OS Voice Pipeline.

Provides wake-word detection, speech-to-text (Whisper), and text-to-speech (Kokoro)
for the NOVA AI-native operating system.

Typical usage:
    from nova_voice.wake_word import WakeWordDetector
    from nova_voice.stt import SpeechToText
    from nova_voice.tts import TextToSpeech
    from nova_voice.main import VoicePipeline

Modules:
    wake_word: Picovoice Porcupine wake-word detector.
    stt: faster-whisper speech-to-text engine.
    tts: Kokoro ONNX text-to-speech engine.
    main: VoicePipeline orchestrator with WebSocket client.
"""

from nova_voice.wake_word import WakeWordDetector
from nova_voice.stt import SpeechToText
from nova_voice.tts import TextToSpeech
from nova_voice.main import VoicePipeline

__version__ = "0.1.0"
__all__ = [
    "WakeWordDetector",
    "SpeechToText",
    "TextToSpeech",
    "VoicePipeline",
]
