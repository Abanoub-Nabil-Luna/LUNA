import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from luna_integrations.ocr import OCRReader
from luna_integrations.speech import LocalWhisperSTT, WakeWordDetector


class OptionalModelTests(unittest.TestCase):
    def test_whisper_refuses_missing_local_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing-model"
            audio = Path(tmp) / "sample.wav"
            audio.write_bytes(b"placeholder")
            with self.assertRaises(FileNotFoundError):
                LocalWhisperSTT(missing).transcribe(audio)

    def test_wake_word_refuses_missing_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "luna-arabic.onnx"
            with self.assertRaises(FileNotFoundError):
                WakeWordDetector(missing).predict(b"audio")

    def test_ocr_refuses_missing_image(self):
        with self.assertRaises(FileNotFoundError):
            OCRReader().read("not-a-real-image.png")

    def test_ocr_reads_maintained_result_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "sample.png"
            image.write_bytes(b"image")
            reader = OCRReader(confidence=0.5)
            with patch.object(reader, "_get_engine", return_value=lambda _path: SimpleNamespace(
                txts=("LUNA", "low confidence"), scores=(0.99, 0.1)
            )):
                self.assertEqual(reader.read(image), "LUNA")


if __name__ == "__main__":
    unittest.main()
