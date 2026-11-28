"""Bounded, read-only extraction for common office documents."""
from pathlib import Path
from zipfile import BadZipFile


class DocumentReadError(RuntimeError):
    pass


class DocumentReader:
    SUPPORTED = {".pdf", ".docx", ".xlsx", ".pptx"}
    MAX_FILE_BYTES = 20 * 1024 * 1024
    DEFAULT_MAX_CHARS = 40_000

    def read(self, path, max_chars: int = DEFAULT_MAX_CHARS) -> str:
        file_path = Path(path).expanduser()
        if not file_path.exists() or not file_path.is_file():
            raise FileNotFoundError(str(file_path))
        if file_path.suffix.lower() not in self.SUPPORTED:
            raise DocumentReadError(f"Unsupported document type: {file_path.suffix}")
        if file_path.stat().st_size > self.MAX_FILE_BYTES:
            raise DocumentReadError("The document exceeds the 20 MB safety limit.")
        if not isinstance(max_chars, int) or max_chars < 1:
            raise ValueError("max_chars must be a positive integer.")
        try:
            suffix = file_path.suffix.lower()
            if suffix == ".pdf":
                text = self._pdf(file_path)
            elif suffix == ".docx":
                text = self._docx(file_path)
            elif suffix == ".xlsx":
                text = self._xlsx(file_path)
            else:
                text = self._pptx(file_path)
        except ImportError as exc:
            package = {
                ".pdf": "pypdf", ".docx": "python-docx",
                ".xlsx": "openpyxl", ".pptx": "python-pptx",
            }[file_path.suffix.lower()]
            raise DocumentReadError(
                f"Missing optional package '{package}'. Install requirements-documents.txt."
            ) from exc
        except (BadZipFile, OSError, ValueError) as exc:
            raise DocumentReadError(f"Could not read document: {exc}") from exc
        text = text.strip()
        return text[:max_chars]

    @staticmethod
    def _pdf(path):
        from pypdf import PdfReader
        reader = PdfReader(str(path), strict=False)
        parts = []
        for page in reader.pages[:100]:
            parts.append(page.extract_text() or "")
        return "\n".join(parts)

    @staticmethod
    def _docx(path):
        from docx import Document
        document = Document(str(path))
        return "\n".join(p.text for p in document.paragraphs if p.text.strip())

    @staticmethod
    def _xlsx(path):
        from openpyxl import load_workbook
        workbook = load_workbook(str(path), read_only=True, data_only=True)
        try:
            parts = []
            for sheet in workbook.worksheets[:20]:
                parts.append(f"[Sheet: {sheet.title}]")
                for row in sheet.iter_rows(max_row=200, max_col=30, values_only=True):
                    values = [str(value) for value in row if value is not None]
                    if values:
                        parts.append("\t".join(values))
            return "\n".join(parts)
        finally:
            workbook.close()

    @staticmethod
    def _pptx(path):
        from pptx import Presentation
        presentation = Presentation(str(path))
        parts = []
        for index, slide in enumerate(presentation.slides):
            if index >= 100:
                break
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text.strip():
                    parts.append(shape.text)
        return "\n".join(parts)
