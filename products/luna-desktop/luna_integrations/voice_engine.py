"""On-demand offline STT routing for existing recorded audio files."""
from __future__ import annotations

import wave
from pathlib import Path

from .speech import LocalWhisperSTT, VoskSTT, SpeechUnavailable


class VoiceEngine:
    """Prefer a configured Vosk model for low RAM; otherwise use local Whisper.

    Models are never downloaded. The engine accepts mono PCM WAV and loads a
    recognizer only when transcribe() is called.
    """
    def __init__(self, vosk_model=None, whisper_model=None, language="ar"):
        self.vosk_model = Path(vosk_model).expanduser() if vosk_model else None
        self.whisper_model = Path(whisper_model).expanduser() if whisper_model else None
        self.language = language
        self._backend = None
        self._recognizer = None

    @staticmethod
    def _validate_wav(path):
        with wave.open(str(path), "rb") as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
                raise ValueError("VoiceEngine expects mono, 16-bit PCM WAV audio.")
            if audio.getframerate() not in (8000, 16000, 22050, 44100, 48000):
                raise ValueError("Unsupported WAV sample rate.")

    def selected_backend(self):
        if self.vosk_model and self.vosk_model.is_dir():
            return "vosk"
        if self.whisper_model and self.whisper_model.is_dir():
            return "faster-whisper"
        raise SpeechUnavailable("No local speech model configured. Add a Vosk or Faster-Whisper model directory.")

    def transcribe(self, audio_path) -> str:
        path = Path(audio_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        self._validate_wav(path)
        backend = self.selected_backend()
        if self._recognizer is None or self._backend != backend:
            if backend == "vosk":
                self._recognizer = VoskSTT(self.vosk_model)
            else:
                self._recognizer = LocalWhisperSTT(self.whisper_model, language=self.language)
            self._backend = backend
        return self._recognizer.transcribe(path)

    def unload(self):
        self._recognizer = None
        self._backend = None
