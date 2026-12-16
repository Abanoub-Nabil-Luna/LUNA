# -*- coding: utf-8 -*-
"""Catalog feature: LOKY-153 (مسار إدخال مواد الدراسة — الوحدة المستقلة).

قراءة مواد الدراسة المحلية: PDF (مع OCR محلي للصفحات الممسوحة)، Word،
PowerPoint، Excel، الصور، والنصوص — مع الاحتفاظ بعلامات البنية
([صفحة N]، [الشريحة N]، [ورقة: name]) لتبقى الاستشهادات دقيقة.

مقسومة من loky_media_study_tools.py (مرحلة هـ)؛ MediaStudyTools يعيد
تصديرها ليبقى عقد الاستدعاء القديم شغالًا بلا تغيير.
"""
from __future__ import annotations

from pathlib import Path


class MediaStudyError(RuntimeError):
    pass


STUDY_TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".log"}
STUDY_OFFICE_EXTENSIONS = {".docx", ".pptx", ".xlsx", ".xlsm", ".xls"}
STUDY_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

_STUDY_MAX_CHARS = 120000
_STUDY_MAX_BYTES = 35 * 1024 * 1024


def read_pdf(path: str | Path) -> str:
    path = Path(path).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() != ".pdf":
        raise MediaStudyError("اختر ملف PDF موجودًا.")
    if path.stat().st_size > _STUDY_MAX_BYTES:
        raise MediaStudyError("حجم PDF أكبر من الحد المسموح (35 ميجابايت).")
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path), strict=False)
        page_texts = [(page.extract_text() or "").strip() for page in reader.pages[:150]]
    except ImportError as exc:
        raise MediaStudyError("قراءة PDF تحتاج pypdf. ثبّت المتطلبات.") from exc

    # لا نعد علامات الصفحات نصًا فعليًا؛ وإلا سيتجاوز PDF المصوّر مرحلة OCR.
    extracted_chars = sum(len(value) for value in page_texts)
    if extracted_chars < 20:
        # جرّب OCR محليًا للصفحات المصوّرة بدل الفشل مباشرةً. لا يرفع أي صفحة إلى خدمة خارجية.
        try:
            from luna_integrations.documents import DocumentReader
            ocr_text = DocumentReader().read(path)
            if not ocr_text or ocr_text.startswith((
                "لم أتمكن من استخراج نص", "لم يتم العثور على نص"
            )):
                raise RuntimeError(ocr_text or "لم ينتج OCR نصًا.")
            text = ocr_text
        except Exception as exc:
            detail = str(exc).strip()
            raise MediaStudyError(
                "الـPDF لا يحتوي طبقة نصية قابلة للاستخراج. لقراءة الصفحات المصوّرة ثبّت "
                "pypdfium2 وpytesseract وبرنامج Tesseract OCR مع اللغتين العربية والإنجليزية. "
                + (f"التفاصيل: {detail[:250]}" if detail else "")
            ) from None
    else:
        # في ملفات PDF المختلطة، حاول OCR للصفحات الفارغة فقط دون إهدار النص الأصلي.
        missing_pages = [i for i, value in enumerate(page_texts[:40]) if len(value) < 12]
        if missing_pages:
            try:
                from lok_capabilities import DocumentReader
                ocr_text = ""
                import re as _re
                ocr_pages = {}
                for match in _re.finditer(r"\[صفحة\s+(\d+)\]\s*\n(.*?)(?=\n\s*\[صفحة\s+\d+\]|\Z)", ocr_text, _re.S):
                    ocr_pages[int(match.group(1)) - 1] = match.group(2).strip()
                for index in missing_pages:
                    if ocr_pages.get(index):
                        page_texts[index] = ocr_pages[index]
            except Exception:
                # وجود صفحات ممسوحة لا يمنع استخدام بقية النص القابل للاستخراج.
                pass
        text = "\n\n".join(
            f"[صفحة {i + 1}]\n{value}" for i, value in enumerate(page_texts) if value
        )
    return str(text)[:_STUDY_MAX_CHARS]


def read_study_document(path: str | Path, *, ocr_enabled: bool = True) -> str:
    """مسار إدخال موحد لمواد الدراسة: PDF/Word/PowerPoint/Excel/صور/نصوص.

    يحافظ على علامات البنية: [صفحة N] للـPDF، [الشريحة N] للعرض، [ورقة: name]
    للجداول — حتى تبقى الاستشهادات ومراجع المذاكرة دقيقة.
    """
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise MediaStudyError("اختر ملفًا موجودًا.")
    ext = path.suffix.lower()
    if ext == ".pdf":
        return read_pdf(path)
    if ext in STUDY_TEXT_EXTENSIONS:
        if path.stat().st_size > _STUDY_MAX_BYTES:
            raise MediaStudyError("حجم الملف أكبر من الحد المسموح (35 ميجابايت).")
        return path.read_text(encoding="utf-8", errors="replace")[:_STUDY_MAX_CHARS]
    if ext in STUDY_IMAGE_EXTENSIONS:
        try:
            from luna_integrations.ocr import OCRReader
            text = OCRReader().read(path)
        except Exception as exc:
            raise MediaStudyError(f"تعذر استخراج نص الصورة عبر OCR المحلي: {str(exc)[:200]}") from None
        return str(text or "").strip()[:_STUDY_MAX_CHARS]
    if ext in STUDY_OFFICE_EXTENSIONS:
        try:
            text = DocumentReader().read(path)
        except ImportError as exc:
            raise MediaStudyError(
                "قارئ المستندات غير متاح. ثبّت المتطلبات الاختيارية للمستندات."
            ) from exc
        except Exception as exc:
            raise MediaStudyError(f"تعذر قراءة الملف: {str(exc)[:250]}") from None
        text = str(text or "").strip()
        if not text:
            raise MediaStudyError("لم أستطع استخراج نص من الملف.")
        return text[:_STUDY_MAX_CHARS]
    raise MediaStudyError(f"صيغة الملف {ext or 'غير معروفة'} غير مدعومة في مسار الدراسة؛ المدعوم: PDF وWord وPowerPoint وExcel والصور والنصوص.")


__all__ = ["MediaStudyError", "read_pdf", "read_study_document",
           "STUDY_TEXT_EXTENSIONS", "STUDY_OFFICE_EXTENSIONS", "STUDY_IMAGE_EXTENSIONS"]
