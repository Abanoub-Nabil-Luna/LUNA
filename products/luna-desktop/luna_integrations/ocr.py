"""Lazy RapidOCR adapter; no background scanning or model downloads by LUNA."""
from pathlib import Path


class OCRUnavailable(RuntimeError):
    pass


class OCRReader:
    MAX_IMAGE_BYTES = 12 * 1024 * 1024
    SUPPORTED = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

    def __init__(self, confidence: float = 0.45):
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1.")
        self.confidence = confidence
        self._engine = None

    def _get_engine(self):
        if self._engine is None:
            try:
                from rapidocr import RapidOCR
            except ImportError as exc:
                raise OCRUnavailable(
                    "Install the current RapidOCR CPU backend from requirements-ocr.txt."
                ) from exc
            self._engine = RapidOCR()
        return self._engine

    def read(self, image_path) -> str:
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        if path.stat().st_size > self.MAX_IMAGE_BYTES:
            raise ValueError("Image exceeds the 12 MB OCR limit.")
        if path.suffix.lower() not in self.SUPPORTED:
            raise ValueError("Unsupported image format.")
        result = self._get_engine()(str(path))
        texts = getattr(result, "txts", None) or ()
        scores = getattr(result, "scores", None) or ()
        lines = []
        for text, score in zip(texts, scores):
            try:
                value, confidence = str(text).strip(), float(score)
            except (TypeError, ValueError):
                continue
            if value and confidence >= self.confidence:
                lines.append(value)
        return "\n".join(lines)
