"""On-demand local speech adapters; model weights must already exist on disk."""
from pathlib import Path


class SpeechUnavailable(RuntimeError):
    pass


class LocalWhisperSTT:
    """CPU/int8 Faster-Whisper wrapper that refuses model-name auto-downloads."""

    def __init__(self, model_directory, language: str = "ar"):
        self.model_directory = Path(model_directory).expanduser()
        self.language = language
        self._model = None

    def _load(self):
        if not self.model_directory.is_dir():
            raise FileNotFoundError("Local Whisper model directory does not exist; place an approved model there first.")
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise SpeechUnavailable("Install faster-whisper from requirements-stt.txt.") from exc
        self._model = WhisperModel(
            str(self.model_directory), device="cpu", compute_type="int8",
            cpu_threads=2, num_workers=1,
        )
        return self._model

    def transcribe(self, audio_path) -> str:
        path = Path(audio_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        model = self._model or self._load()
        segments, _info = model.transcribe(
            str(path), language=self.language, beam_size=1, vad_filter=True,
        )
        return " ".join(segment.text.strip() for segment in segments if segment.text.strip())


class VoskSTT:
    """Lower-memory local alternative; requires a separately downloaded local model."""

    def __init__(self, model_directory, sample_rate: int = 16000):
        self.model_directory = Path(model_directory).expanduser()
        self.sample_rate = int(sample_rate)
        self._model = None

    def transcribe(self, audio_path) -> str:
        import json
        import wave
        path = Path(audio_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        if not self.model_directory.is_dir():
            raise FileNotFoundError("Local Vosk model directory does not exist.")
        try:
            from vosk import Model, KaldiRecognizer
        except ImportError as exc:
            raise SpeechUnavailable("Install the lightweight Vosk adapter from requirements-stt-lite.txt.") from exc
        if self._model is None:
            self._model = Model(str(self.model_directory))
        with wave.open(str(path), "rb") as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
                raise ValueError("Vosk requires mono 16-bit PCM WAV audio.")
            recognizer = KaldiRecognizer(self._model, audio.getframerate())
            parts = []
            while True:
                chunk = audio.readframes(4000)
                if not chunk:
                    break
                if recognizer.AcceptWaveform(chunk):
                    value = json.loads(recognizer.Result())
                    if value.get("text"):
                        parts.append(value["text"])
            final = json.loads(recognizer.FinalResult())
            if final.get("text"):
                parts.append(final["text"])
        return " ".join(parts)


class WakeWordDetector:
    """Wake-word adapter requiring a user-supplied local model file."""

    def __init__(self, model_path):
        self.model_path = Path(model_path).expanduser()
        self._model = None

    def _load(self):
        if not self.model_path.is_file():
            raise FileNotFoundError("A custom LUNA wake-word model file is required; no model is bundled.")
        try:
            from openwakeword.model import Model
        except ImportError as exc:
            raise SpeechUnavailable("Install openWakeWord from requirements-wake-word.txt.") from exc
        self._model = Model(wakeword_models=[str(self.model_path)], inference_framework="onnx")
        return self._model

    def predict(self, audio_frame):
        model = self._model or self._load()
        return model.predict(audio_frame)
