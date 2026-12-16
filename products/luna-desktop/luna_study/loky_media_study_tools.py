"""Catalog feature: LOKY-153.

Media + study export tools for LOKY.

Local-first media processing, source-grounded study exams, image generation via
configured image APIs, and Arabic-capable PDF export. Network/media services are
only called when the user explicitly invokes the matching command.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import shutil
import subprocess
import time
import threading
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

# قراءة مواد الدراسة مقسومة إلى وحدة مستقلة (مرحلة هـ)؛ الأسماء يعاد تصديرها
# هنا ليبقى عقد الاستدعاء القديم (MediaStudyTools.read_pdf وMediaStudyError) شغالًا.
from .loky_study_ingest import (STUDY_IMAGE_EXTENSIONS as _STUDY_IMAGE_EXTENSIONS,
                               STUDY_OFFICE_EXTENSIONS as _STUDY_OFFICE_EXTENSIONS,
                               STUDY_TEXT_EXTENSIONS as _STUDY_TEXT_EXTENSIONS,
                               MediaStudyError,
                               read_pdf as _ingest_read_pdf,
                               read_study_document as _ingest_read_study_document)


def _safe_name(value: str, limit: int = 70) -> str:
    value = re.sub(r"[^\w\-]+", "_", str(value or "study"), flags=re.UNICODE).strip("_")
    return (value[:limit] or "study")


_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")


def _shape_arabic(value: str) -> str:
    """Convert logical Arabic text to visual order (shaped + bidi) for ReportLab.

    Must be applied to ONE already-wrapped line at a time. If the two libraries are
    missing we raise instead of silently returning raw text (raw text is drawn
    left-to-right and shows up reversed in the PDF).
    """
    text = str(value or "")
    if not _ARABIC_RE.search(text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
    except ImportError as exc:
        raise MediaStudyError(
            "لازم تثبّت arabic-reshaper و python-bidi عشان العربي يظهر صح في PDF: "
            "pip install arabic-reshaper python-bidi") from exc
    return get_display(arabic_reshaper.reshape(text), base_dir="R")


def _wrap_visual(text: str, font_name: str, font_size: float, max_width: float) -> list[str]:
    """Wrap LOGICAL text by width, then shape each line. Returns visual-order lines."""
    from reportlab.pdfbase import pdfmetrics

    def width(chunk: str) -> float:
        return pdfmetrics.stringWidth(_shape_arabic(chunk), font_name, font_size)

    lines: list[str] = []
    current = ""
    for word in str(text or "").split(" "):
        candidate = word if not current else current + " " + word
        if width(candidate) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        # single word wider than the line: split by characters
        while width(word) > max_width and len(word) > 1:
            cut = len(word)
            while cut > 1 and width(word[:cut]) > max_width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current or not lines:
        lines.append(current)
    return [_shape_arabic(line) for line in lines]


def _font_paths() -> list[Path]:
    """Regular Arabic-capable fonts, best first (kept for compatibility)."""
    return [regular for regular, _bold in _font_pairs()]


def _font_pairs(project_dir: str | Path | None = None) -> list[tuple[Path, Path | None]]:
    """(regular, bold-or-None) pairs. A ``fonts/`` folder next to the project wins, so you can drop in
    a nicer Arabic font (e.g. Amiri, Cairo, Noto Naskh Arabic): name files ...Regular.ttf and ...Bold.ttf."""
    pairs: list[tuple[Path, Path | None]] = []
    here = Path(project_dir) if project_dir else Path(__file__).resolve().parent
    custom = sorted((here / "fonts").glob("*.ttf")) if (here / "fonts").is_dir() else []
    if custom:
        bold = next((f for f in custom if "bold" in f.name.lower()), None)
        regular = next((f for f in custom if "bold" not in f.name.lower()), None)
        if regular:
            pairs.append((regular, bold))
    if os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        pairs += [(fonts / "arial.ttf", fonts / "arialbd.ttf"), (fonts / "tahoma.ttf", fonts / "tahomabd.ttf"),
                  (fonts / "segoeui.ttf", fonts / "segoeuib.ttf"), (fonts / "calibri.ttf", fonts / "calibrib.ttf")]
    bundled = Path(__file__).resolve().parents[2] / "assets" / "fonts"
    if (bundled / "IBMPlexSansArabic-Regular.ttf").is_file():
        pairs.append((bundled / "IBMPlexSansArabic-Regular.ttf", bundled / "IBMPlexSansArabic-Bold.ttf"))
    linux = Path("/usr/share/fonts/truetype")
    pairs += [(linux / "dejavu" / "DejaVuSans.ttf", linux / "dejavu" / "DejaVuSans-Bold.ttf"),
              (linux / "freefont" / "FreeSans.ttf", linux / "freefont" / "FreeSansBold.ttf")]
    result = []
    for regular, bold in pairs:
        if regular.is_file():
            result.append((regular, bold if bold and bold.is_file() else None))
    return result


_TABLE_SEP = re.compile(r":?-{2,}:?")


def _parse_blocks(content: str) -> list[tuple[str, Any]]:
    """Light Markdown -> blocks: h1/h2/h3, p, hr, code, table, space."""
    lines = str(content or "").splitlines()
    blocks: list[tuple[str, Any]] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            blocks.append(("space", "")); i += 1; continue
        if line.startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i].rstrip()); i += 1
            i += 1
            blocks.append(("code", "\n".join(code))); continue
        if re.fullmatch(r"[-*_]{3,}", line):
            blocks.append(("hr", "")); i += 1; continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading:
            blocks.append((f"h{min(len(heading.group(1)), 3)}", heading.group(2).strip())); i += 1; continue
        if line.startswith("|") and line.count("|") >= 2:
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(_TABLE_SEP.fullmatch(c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                blocks.append(("table", rows))
            continue
        blocks.append(("p", re.sub(r"^[-•*]\s+", "• ", line))); i += 1
    return blocks


def create_pdf(project_dir: str | Path, title: str, sections: Iterable[tuple[str, str]],
               images: Iterable[str | Path] = (), filename: str | None = None,
               section_images: dict[int, list[str | Path]] | None = None) -> Path:
    """Create a readable A4 PDF, with optional local images and Arabic shaping."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_RIGHT, TA_LEFT, TA_CENTER
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Image as RLImage,
                                        KeepTogether, HRFlowable)
    except ImportError as exc:
        raise MediaStudyError("إنشاء PDF يحتاج reportlab. ثبّت requirements.txt أولًا.") from exc

    root = Path(project_dir).resolve()
    out_dir = root / "generated_media"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (filename or f"{_safe_name(title)}_{datetime.now():%Y%m%d_%H%M%S}.pdf")
    if target.suffix.lower() != ".pdf":
        target = target.with_suffix(".pdf")

    font_name = bold_name = "Helvetica"
    for regular, bold in _font_pairs(root):
        try:
            pdfmetrics.registerFont(TTFont("LOKYArabic", str(regular)))
            font_name = bold_name = "LOKYArabic"
            if bold:
                try:
                    pdfmetrics.registerFont(TTFont("LOKYArabicBold", str(bold)))
                    bold_name = "LOKYArabicBold"
                except Exception:
                    pass
            break
        except Exception:
            continue

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("LOKYTitle", parent=styles["Title"], fontName=font_name,
                                 fontSize=20, leading=28, alignment=TA_CENTER,
                                 textColor=colors.HexColor("#18324b"), spaceAfter=12)
    heading_style = ParagraphStyle("LOKYHeading", parent=styles["Heading2"], fontName=bold_name,
                                   fontSize=14, leading=21, alignment=TA_RIGHT,
                                   textColor=colors.HexColor("#245b82"), spaceBefore=12, spaceAfter=6)
    body_style = ParagraphStyle("LOKYBody", parent=styles["BodyText"], fontName=font_name,
                                fontSize=10.5, leading=17, alignment=TA_RIGHT,
                                spaceAfter=5)
    small_style = ParagraphStyle("LOKYSmall", parent=body_style, fontSize=9, leading=14,
                                 textColor=colors.HexColor("#606b75"))
    h1_style = ParagraphStyle("LOKYH1", parent=heading_style, fontSize=17, leading=25, spaceBefore=14,
                              textColor=colors.HexColor("#18324b"))
    h3_style = ParagraphStyle("LOKYH3", parent=heading_style, fontSize=12, leading=18, spaceBefore=8,
                              textColor=colors.HexColor("#2f5d7c"))
    cell_style = ParagraphStyle("LOKYCell", parent=body_style, fontSize=9.5, leading=13, spaceAfter=0)
    head_cell_style = ParagraphStyle("LOKYHeadCell", parent=cell_style, fontName=bold_name)

    avail = A4[0] - 36 * mm - 4

    def add_lines(text, style, size):
        for visual in _wrap_visual(text, style.fontName, size, avail):
            story.append(Paragraph(html.escape(visual), style))

    def add_table(rows):
        from reportlab.platypus import Table, TableStyle
        ncols = max(len(r) for r in rows)
        col_w = avail / ncols
        data = []
        for r_index, row in enumerate(rows):
            row = row + [""] * (ncols - len(row))
            style = head_cell_style if r_index == 0 else cell_style
            cells = [Paragraph("<br/>".join(html.escape(v) for v in
                                            _wrap_visual(cell, style.fontName, style.fontSize, col_w - 12)), style)
                     for cell in row]
            data.append(cells[::-1])  # RTL: first column on the right
        table = Table(data, colWidths=[col_w] * ncols, repeatRows=1)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#c8d5df")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f0f6")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.extend([Spacer(1, 4), table, Spacer(1, 8)])

    def add_code(code):
        ascii_only = all(ord(ch) < 128 for ch in code)
        code_style = ParagraphStyle("LOKYCode", parent=body_style, fontName="Courier" if ascii_only else font_name,
                                    fontSize=8.5, leading=11.5, alignment=TA_LEFT,
                                    backColor=colors.HexColor("#f3f6f9"), borderPadding=3, spaceAfter=0)
        for code_line in code.splitlines() or [""]:
            story.append(Paragraph(html.escape(code_line).replace(" ", "&nbsp;") or "&nbsp;", code_style))
        story.append(Spacer(1, 6))

    story = []
    add_lines(str(title), title_style, title_style.fontSize)
    add_lines(f"تم الإنشاء بواسطة LOKY — {datetime.now():%Y-%m-%d %H:%M}", small_style, small_style.fontSize)
    story += [HRFlowable(width="100%", thickness=1, color=colors.HexColor("#c8d5df")), Spacer(1, 7)]

    def add_image(image_path):
        path = Path(image_path).expanduser().resolve()
        if not path.is_file():
            return
        try:
            img = RLImage(str(path))
            max_w, max_h = A4[0] - 36 * mm, 145 * mm
            scale = min(max_w / max(1, img.imageWidth), max_h / max(1, img.imageHeight), 1.0)
            img.drawWidth *= scale; img.drawHeight *= scale
            story.extend([Spacer(1, 8), KeepTogether([img]), Spacer(1, 6)])
        except Exception:
            return

    section_images = section_images or {}
    for index, (heading, content) in enumerate(sections):
        if heading:
            add_lines(str(heading), heading_style, heading_style.fontSize)
        for kind, payload in _parse_blocks(content):
            if kind == "space":
                story.append(Spacer(1, 4))
            elif kind == "hr":
                story.append(HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#c8d5df"),
                                        spaceBefore=4, spaceAfter=6))
            elif kind == "h1":
                add_lines(payload, h1_style, h1_style.fontSize)
            elif kind == "h2":
                add_lines(payload, heading_style, heading_style.fontSize)
            elif kind == "h3":
                add_lines(payload, h3_style, h3_style.fontSize)
            elif kind == "table":
                add_table(payload)
            elif kind == "code":
                add_code(payload)
            else:
                add_lines(payload, body_style, body_style.fontSize)
        for image_path in section_images.get(index, []):
            add_image(image_path)

    for image_path in images:
        add_image(image_path)

    def page(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#d7e0e8"))
        canvas.line(18 * mm, 15 * mm, A4[0] - 18 * mm, 15 * mm)
        canvas.setFont(font_name, 8)
        canvas.setFillColor(colors.HexColor("#657585"))
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, _shape_arabic(f"LOKY  •  صفحة {doc.page}"))
        canvas.restoreState()

    try:
        doc = SimpleDocTemplate(str(target), pagesize=A4, rightMargin=18 * mm,
                                leftMargin=18 * mm, topMargin=18 * mm, bottomMargin=22 * mm,
                                title=str(title)[:200], author="LOKY")
        doc.build(story, onFirstPage=page, onLaterPages=page)
    except Exception as exc:
        try: target.unlink(missing_ok=True)
        except Exception: pass
        raise MediaStudyError(f"تعذر إنشاء PDF: {type(exc).__name__}: {exc}") from exc
    if not target.is_file() or target.stat().st_size < 500:
        raise MediaStudyError("لم يتم إنشاء PDF صالح.")
    return target


def clean_reply_for_pdf(reply: str, keep_structure: bool = False) -> str:
    """Convert a LOKY Markdown reply to readable plain text for PDF export.

    Local-file link tokens are replaced with their human-readable labels; path
    resolution and image embedding are handled by the trusted desktop UI layer.
    """
    text = str(reply or "")
    text = re.sub(r"\[\[LOKY_LINK\|([^|\]\n]{1,100})\|([^\]\n]+)\]\]",
                  lambda match: match.group(1), text)
    if not keep_structure:
        text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", text)
    if keep_structure:
        # نُبقي أسوار الكود ```، ونزيل علامات الكود المضمّنة فقط
        text = re.sub(r"(?<!`)`([^`\n]+)`(?!`)", r"\1", text)
    else:
        text = text.replace("```", "").replace("`", "")
    return text.strip()


def parse_mcq_answers(raw: str) -> list[int]:
    """Parse answer sequences written as Arabic letters, A-D, or 1-4."""
    tokens = re.findall(r"(?:\d+\s*[-:.)]\s*)?([أابجدA-Da-d1-4])", str(raw or ""))
    mapping = {"أ": 0, "ا": 0, "a": 0, "1": 0,
               "ب": 1, "b": 1, "2": 1, "ج": 2, "c": 2, "3": 2,
               "د": 3, "d": 3, "4": 3}
    result = []
    for token in tokens:
        key = token.lower() if token.isascii() else token
        if key in mapping:
            result.append(mapping[key])
    return result


def _norm_edit_text(text: str) -> str:
    t = str(text or "").lower()
    t = re.sub(r"[ً-ٰٟـ]", "", t)          # tashkeel + tatweel
    t = t.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}))
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return t


def local_edit_image(source: Path, instruction: str, output_dir: Path) -> tuple[Path, list[str]]:
    """Apply simple edits locally with Pillow (no network). Raises MediaStudyError if nothing is understood."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    t = _norm_edit_text(instruction)
    done: list[str] = []
    try:
        with Image.open(source) as opened:
            opened.load()
            img = ImageOps.exif_transpose(opened)
            has_alpha = "A" in img.getbands() or (img.mode == "P" and "transparency" in img.info)
            img = img.convert("RGBA" if has_alpha else "RGB")
    except Exception as exc:
        raise MediaStudyError("تعذر قراءة الصورة. تأكد إنها PNG/JPG/WEBP صالحة.") from exc

    def num(pattern: str):
        m = re.search(pattern, t)
        return float(m.group(1)) if m else None

    def split_alpha(image):
        if image.mode == "RGBA":
            return image.convert("RGB"), image.getchannel("A")
        return image, None

    def join_alpha(rgb, alpha):
        if alpha is not None:
            rgb = rgb.convert("RGBA"); rgb.putalpha(alpha)
        return rgb

    down = bool(re.search(r"اغمق|اظلم|ادكن|غامق|\bاقل\b|قلل|خفف|خفض|darker|\bdim\b|decrease|reduce|lower|\bless\b", t))

    # --- geometry first ---
    if re.search(r"قص\s*(?:ال\w+\s*)?مربع|crop\s*(?:to\s*)?square|مربع\s*(?:ال)?قص", t):
        w, h = img.size; side = min(w, h)
        img = img.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
        done.append("قص مربع من المنتصف")
    if re.search(r"راسا\s*علي\s*عقب|upside\s*down", t):
        img = img.rotate(180, expand=True); done.append("تدوير 180°")
    elif re.search(r"\b(?:دور|ادور|لف|ادر|تدوير|دوران|rotate|turn)\w*", t):
        deg = num(r"(\d{1,3})\s*(?:درج|°|deg)") or num(r"(?:rotate|turn|دور|لف|ادر|تدوير)\w*\s*(\d{1,3})") or 90.0
        clockwise = not re.search(r"يسار|شمال|left|counter", t)
        img = img.rotate(-deg if clockwise else deg, expand=True, resample=Image.BICUBIC)
        done.append(f"تدوير {int(deg)}° " + ("يمين" if clockwise else "يسار"))
    if re.search(r"(?:اقلب|قلب|انعكاس|flip|mirror|مرايه|مراه)", t) and not re.search(r"راسا\s*علي\s*عقب|upside", t):
        if re.search(r"عمودي|راسي|vertical", t):
            img = ImageOps.flip(img); done.append("قلب رأسي")
        else:
            img = ImageOps.mirror(img); done.append("قلب أفقي (مرآة)")

    # --- colour / tone ---
    rgb, alpha = split_alpha(img)
    if re.search(r"ابيض\s*و?\s*اسود|اسود\s*و?\s*ابيض|رمادي|grayscale|greyscale|gr[ae]y|black\s*(?:and|&)\s*white|\bb\s*&\s*w\b|\bbw\b", t):
        rgb = ImageOps.grayscale(rgb).convert("RGB"); done.append("أبيض وأسود")
    if re.search(r"سيبيا|sepia|vintage|(?:لون|شكل|ستايل|تاثير)\s*قديم", t):
        gray = ImageOps.grayscale(rgb)
        rgb = ImageOps.colorize(ImageOps.autocontrast(gray), black="#2b1a0c", white="#f4e3c1", mid="#a67c52")
        done.append("سيبيا")
    if re.search(r"عكس\s*(?:ال)?الوان|negative|invert", t):
        rgb = ImageOps.invert(rgb); done.append("عكس الألوان")
    if re.search(r"سطوع|اضاءه|اضاء|فاتح|افتح|اغمق|اظلم|ادكن|غامق|brighter|brightness|darker|lighten|dim\b", t):
        pct = num(r"(\d{1,3})\s*%")
        factor = (1 - (pct or 30) / 100) if down else (1 + (pct or 30) / 100)
        rgb = ImageEnhance.Brightness(rgb).enhance(max(0.1, min(factor, 3.0)))
        done.append("تقليل السطوع" if down else "زيادة السطوع")
    if re.search(r"تباين|contrast", t):
        rgb = ImageEnhance.Contrast(rgb).enhance(0.7 if down else 1.35)
        done.append("تقليل التباين" if down else "زيادة التباين")
    if re.search(r"تشبع|حيويه|زاهي|saturat|vivid|vibrant|باهت|muted|desaturate|الوان\s*اكتر|الوان\s*اقوي", t):
        low = bool(re.search(r"باهت|muted|desaturate|اقل\s*تشبع", t)) or down
        rgb = ImageEnhance.Color(rgb).enhance(0.6 if low else 1.5)
        done.append("تقليل التشبع" if low else "زيادة التشبع")
    if re.search(r"غبش|ضبابي|بلور|طمس|تمويه|blur", t):
        radius = num(r"(\d{1,2})\s*(?:px|بكسل)") or max(2.0, min(rgb.size) / 120)
        rgb = rgb.filter(ImageFilter.GaussianBlur(radius)); done.append("تغبيش")
    if re.search(r"حده|حاد\b|حادة|اوضح|sharpen|sharper|crisp", t):
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2, percent=160, threshold=2)); done.append("زيادة الحدّة")
    if re.search(r"حسن|تحسين|improve|enhance|auto\s*(?:fix|enhance)|جوده\s*اعلي", t) and not done:
        rgb = ImageOps.autocontrast(rgb, cutoff=1)
        rgb = ImageEnhance.Color(rgb).enhance(1.15)
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2, percent=110, threshold=2))
        done.append("تحسين تلقائي (تباين + ألوان + حدّة)")
    img = join_alpha(rgb, alpha)

    # --- resize last ---
    if re.search(r"صغر|تصغير|كبر|تكبير|حجم|resize|scale|downscale|upscale|ضاعف|ضعف", t):
        m = re.search(r"(\d{2,5})\s*[x×*]\s*(\d{2,5})", t)
        if m:
            size = (int(m.group(1)), int(m.group(2)))
        else:
            pct = num(r"(\d{1,4})\s*%")
            if pct is None:
                pct = 50.0 if re.search(r"نص\s*الحجم|صغر|تصغير|down|half", t) else 200.0
            size = (int(img.width * pct / 100), int(img.height * pct / 100))
            px = num(r"(\d{2,5})\s*(?:px|بكسل)")
            if px:
                ratio = px / max(img.size); size = (int(img.width * ratio), int(img.height * ratio))
        size = (max(16, min(size[0], 8192)), max(16, min(size[1], 8192)))
        img = img.resize(size, Image.LANCZOS); done.append(f"تغيير الحجم إلى {size[0]}×{size[1]}")

    # --- background removal needs an optional local model ---
    if re.search(r"(?:شيل|ازل|احذف|امسح|remove|delete)\w*\s*(?:ال)?(?:خلفي|background|bg)", t) and not done:
        try:
            from rembg import remove  # optional dependency
            img = remove(img.convert("RGBA")); done.append("إزالة الخلفية (rembg)")
        except Exception:
            raise MediaStudyError("إزالة الخلفية محليًا تحتاج مكتبة rembg، أو مفتاح GEMINI_API_KEY/OPENAI_API_KEY للتعديل الذكي.") from None

    if not done:
        raise MediaStudyError("مفهمتش تعديل بسيط أقدر أنفذه محليًا من الوصف ده.")
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"image_edit_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.png"
    img.save(target, format="PNG")
    return target, done



# ------------------------------------------------------------------
# فهم أوامر الصور بالعامية المصرية/العربي/الإنجليزي (بدون أي استدعاء شبكة)
# ------------------------------------------------------------------
_IMG_TRANS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ئ": "ي", "ؤ": "و",
                            "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9"})
_IMG_FILLERS = {"ممكن", "لو", "سمحت", "من", "فضلك", "يا", "لوكي", "لوك", "هل", "تقدر", "بتقدر", "تستطيع", "يمكنك", "يمكن",
                "عايزك", "عاوزك", "محتاجك", "نفسي", "احتاج", "الله", "يخليك", "بالله", "طيب", "يلا", "ياريت", "انت", "انتا",
                "لي", "لى", "لنا", "ليا", "لينا", "لو", "تعمل", "تعمللي", "تعملي", "تبعتلي", "تبعت", "تولد", "تنشي", "تصمم",
                "ترسم", "ترسملي", "تجيب", "تجيبلي", "تورينى", "تورني", "تعرف", "ينفع", "هتقدر", "تقدرش", "بتعرف"}
_IMG_VERBS = {"ابعت", "ابعتلي", "ابعتلى", "ارسل", "ارسلي", "ارسللي", "ارسم", "ارسملي", "ارسمي", "هات", "هاتلي", "هاتلى",
              "وريني", "ورينى", "اوريني", "اعرض", "اعرضلي", "عايز", "عاوز", "عايزه", "عاوزه", "محتاج", "محتاجه", "اريد",
              "ابغي", "اعمل", "اعملي", "اعمللي", "اعملى", "انشي", "انشيء", "انشئ", "ولد", "ولدلي", "ولدي", "صمم", "صممي",
              "صمملي", "جهز", "جهزلي", "جيب", "جيبلي", "عمل", "انشاء", "توليد", "تصميم", "ارسال", "بعت",
              "تعمل", "تعمللي", "تعملي", "تبعتلي", "تبعت", "تولد", "تنشي", "تصمم", "ترسم", "ترسملي", "تجيب", "تجيبلي"}
_IMG_DRAW = {"ارسم", "ارسملي", "ارسمي", "ترسم", "ترسملي"}
_IMG_NOUNS = {"صوره", "صور", "صورتين", "رسمه", "لوحه", "بوستر", "لوجو", "شعار", "ايموجي", "ستيكر", "خلفيه", "بانر"}
_IMG_COUNT_WORDS = {"اتنين": 2, "اثنين": 2, "تنتين": 2, "تلات": 3, "ثلاث": 3, "تلاتة": 3, "تلاته": 3, "ثلاثه": 3,
                    "اربع": 4, "اربعه": 4, "اربعة": 4, "خمس": 5, "خمسه": 5, "ست": 6, "ستة": 6}
_IMG_DENY = re.compile(r"(?:^|\s)(?:ايه|اية|ازاي|كيف|ليه|لماذا|لما|الفرق|اشرح\w*|فسر\w*|حلل\w*|وضح\w*|معني|يعني|ما\s+هي|"
                       r"ما\s+هو|ماذا|مين|امتي|متي)(?:\s|$|؟|\?)")
_IMG_EN = re.compile(
    r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:send|create|generate|make|draw|show|give|produce|design|paint|render)\s+(?:me\s+|us\s+)?"
    r"(?:(\d+)\s+)?(?:an?\s+|some\s+)?(?:images?|pictures?|photos?|illustrations?|logos?|posters?|drawings?)\s*"
    r"(?:of|about|showing|for|with|depicting)?\s*(.*?)\s*[.!?؟]*\s*$", re.I | re.S)
_IMG_EN_Q = re.compile(r"^\s*(?:how|what|why|where|when|which|who|explain|is|are|does|do)\b", re.I)
_IMG_WORD = re.compile(r"[^\s،,؛;:!?؟.()\[\]{}\"«»]+")
_IMG_COUNT = re.compile(r"\s*(\d{1,2})(?:\s*(?:-|–|الي|او)\s*(\d{1,2}))?(?=\s)")


def parse_image_request(text: str) -> tuple[int, str] | None:
    """(عدد الصور 1-4, وصف الصورة) لو الرسالة طلب صورة صريح، أو None لو لأ.

    «ابعتلي صورة» من غير وصف بترجّع (1, "") عشان LOKY يطلب الوصف بدل ما الطلب يروح للشات.
    أسئلة زي «ازاي اعمل صورة في كانفا؟» و«هل تقدر تولد صور؟» و«اشرحلي الصورة» ما بتتحسبش طلب توليد.
    """
    original = str(text or "").strip()
    if not original or len(original) > 4000:
        return None
    # --- English ---
    if original.isascii() and not _IMG_EN_Q.match(original):
        m = _IMG_EN.match(original)
        if m:
            return max(1, min(int(m.group(1) or 1), 4)), m.group(2).strip()
    norm = original.translate(_IMG_TRANS).lower()      # نفس الطول بالظبط (استبدال حرف بحرف) فالمواضع متطابقة

    def word_at(p: int):
        return _IMG_WORD.match(norm, p + (len(norm) - p - len(norm[p:].lstrip())))

    pos, consumed_verb, asked, drew = 0, False, False, False
    prefix: list[str] = []
    while True:
        m = word_at(pos)
        if not m:
            return None
        w = m.group(0)
        if not (w in _IMG_VERBS or w in _IMG_FILLERS or w in _IMG_DRAW):
            break
        asked = asked or w == "هل"
        consumed_verb = consumed_verb or w in _IMG_VERBS
        drew = drew or w in _IMG_DRAW
        prefix.append(w)
        pos = m.end()
    if not prefix:
        # اسم بس في أول الرسالة («صورة شاملة للمجموعة الشمسية»): لازم يبقى فيه وصف وما يكونش سؤال
        if _IMG_DENY.search(" " + norm + " "):
            return None
    elif _IMG_DENY.search(" " + " ".join(prefix) + " "):
        return None

    # --- عدد الصور (3 / 3-4 / ٣ / تلات) ---
    count, count_found = 1, False
    m = _IMG_COUNT.match(norm, pos)
    if m:
        count, count_found, pos = max(int(m.group(1)), int(m.group(2) or 0)), True, m.end()
    else:
        w = word_at(pos)
        if w and w.group(0) in _IMG_COUNT_WORDS:
            count, count_found, pos = _IMG_COUNT_WORDS[w.group(0)], True, w.end()
    w = word_at(pos)
    if w and w.group(0) in _IMG_NOUNS:
        if w.group(0) == "صورتين":
            count = 2
        pos = w.end()
    elif drew and not count_found:
        pass  # «ارسملي قطة كرتونية»: اللي بعد فعل الرسم هو الوصف نفسه
    else:
        return None

    rest = re.sub(r"^(?:عن|حول|بخصوص|about|of)\s+", "", original[pos:].strip(" \t\r\n؟?.!،,؛;:"), flags=re.I)
    rest = re.sub(r"\s*(?:لو\s+سمحت|من\s+فضلك|يا\s+لوكي|ياريت|please)\s*$", "", rest, flags=re.I).strip(" ،,.؟?!")
    count = max(1, min(count, 4))
    if not rest:
        if asked or not (consumed_verb or drew):
            return None          # «هل تقدر تولد صور؟» / «ممكن صورة؟» = سؤال مش طلب
        return count, ""
    return count, rest


def parse_image_generation_request(text: str) -> dict | None:
    """{'prompt': ..., 'count': 1-4} لو الطلب فيه وصف كافي للتوليد، وإلا None."""
    parsed = parse_image_request(text)
    if not parsed or not parsed[1]:
        return None
    return {"prompt": parsed[1], "count": parsed[0]}


# ---------------------------------------------------------------- video container
_MP4_CODEC_LABELS = {
    "avc1": "H.264", "avc3": "H.264", "hvc1": "H.265/HEVC", "hev1": "H.265/HEVC",
    "av01": "AV1", "vp09": "VP9", "mp4v": "MPEG-4 Visual",
    "mp4a": "AAC/MP4 Audio", "opus": "Opus", "ac-3": "AC-3", "ec-3": "E-AC-3",
    "fLaC": "FLAC", "twos": "PCM", "raw ": "PCM",
}


def _mp4_iter_boxes(f, start: int, end: int, depth: int = 0):
    if depth > 6:
        return
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        header = f.read(8)
        if len(header) < 8:
            return
        size = int.from_bytes(header[:4], "big")
        fourcc = header[4:8]
        hdr_len = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            size = int.from_bytes(ext, "big")
            hdr_len = 16
        elif size == 0:
            size = end - pos
        if size < hdr_len:
            return
        yield fourcc, pos + hdr_len, min(pos + size, end)
        pos += size


def _mp4_find(f, start: int, end: int, path: tuple[bytes, ...], depth: int = 0):
    """يجلب نطاق حمولة أول صندوق يطابق المسار (moov, mvhd) مثلًا."""
    if not path:
        return None
    for fourcc, payload_start, payload_end in _mp4_iter_boxes(f, start, end, depth):
        if fourcc == path[0]:
            if len(path) == 1:
                return (payload_start, payload_end)
            hit = _mp4_find(f, payload_start, payload_end, path[1:], depth + 1)
            if hit:
                return hit
    return None


def _mp4_collect_codecs(f, start: int, end: int, depth: int = 0) -> list[str]:
    found: list[str] = []
    for fourcc, payload_start, payload_end in _mp4_iter_boxes(f, start, end, depth):
        if fourcc == b"stsd" and payload_end - payload_start >= 8:
            f.seek(payload_start + 4)
            entries = f.read(4)
            count = int.from_bytes(entries, "big") if len(entries) == 4 else 0
            pos = payload_start + 8
            for _ in range(min(count, 16)):
                f.seek(pos)
                head = f.read(8)
                if len(head) < 8:
                    break
                entry_size = int.from_bytes(head[:4], "big")
                codec = head[4:8].decode("latin-1", "replace")
                if entry_size >= 8 and codec not in found:
                    found.append(codec)
                if entry_size < 8:
                    break
                pos += entry_size
        elif fourcc in (b"trak", b"mdia", b"minf", b"stbl"):
            found.extend(_mp4_collect_codecs(f, payload_start, payload_end, depth + 1))
    return found


def analyze_video_file(path: str | Path) -> dict[str, Any]:
    """تحليل حاوية MP4/MOV محليًا (قراءة صناديق ISO-BMFF فقط): مدة/أبعاد/ترميزات.

    بلا FFmpeg ولا شبكة ولا مكتبات: تحليل حاوية صافٍ — لا إطارات ولا محتوى بصري،
    والحاوية غير المدعومة تُعلن صراحة بدل ادعاء تحليل لم يحدث.
    """
    path = Path(path)
    if not path.is_file():
        raise MediaStudyError("ملف الفيديو غير موجود.")
    codecs: list[str] = []
    duration_seconds = None
    width = height = None
    brands: list[str] = []
    with path.open("rb") as f:
        f.seek(0, 2)
        file_end = f.tell()
        f.seek(0)
        head = f.read(64)
        if head[4:8] != b"ftyp":
            raise MediaStudyError(
                "الملف ليس حاوية MP4/MOV مدعومة للتحليل المحلي؛ الحاويات الأخرى (MKV/WebM) تحتاج FFmpeg.")
        for fourcc, payload_start, payload_end in _mp4_iter_boxes(f, 0, file_end):
            if fourcc == b"ftyp":
                f.seek(payload_start)
                blob = f.read(min(payload_end - payload_start, 96))
                brands = [blob[i:i + 4].decode("latin-1", "replace").strip()
                          for i in range(0, len(blob) - 3, 4)]
            elif fourcc == b"moov":
                mvhd = _mp4_find(f, payload_start, payload_end, (b"mvhd",))
                if mvhd:
                    f.seek(mvhd[0])
                    body = f.read(min(mvhd[1] - mvhd[0], 32))
                    if len(body) >= 20:
                        version = body[0]
                        if version == 1 and len(body) >= 28:
                            timescale = int.from_bytes(body[20:24], "big")
                            duration = int.from_bytes(body[24:32], "big")
                        else:
                            timescale = int.from_bytes(body[12:16], "big")
                            duration = int.from_bytes(body[16:20], "big")
                        if timescale > 0:
                            duration_seconds = round(duration / timescale, 3)
                codecs = _mp4_collect_codecs(f, payload_start, payload_end)
                tkhd = _mp4_find(f, payload_start, payload_end, (b"trak", b"tkhd",))
                if tkhd and tkhd[1] - tkhd[0] >= 8:
                    f.seek(tkhd[1] - 8)
                    dims = f.read(8)
                    width = int.from_bytes(dims[0:4], "big") / 65536.0
                    height = int.from_bytes(dims[4:8], "big") / 65536.0
    return {
        "format": "mp4-container",
        "brands": brands,
        "duration_seconds": duration_seconds,
        "width": int(width) if width else None,
        "height": int(height) if height else None,
        "codecs": [
            {"fourcc": codec, "label": _MP4_CODEC_LABELS.get(codec, "غير معروف")}
            for codec in codecs
        ],
        "analysis": "container_only",
        "note": "تحليل حاوية فقط: مدة وأبعاد وترميزات — لا إطارات ولا محتوى بصري؛ "
                "استخراج الإطارات يحتاج FFmpeg على الجهاز.",
    }


class MediaStudyTools:
    def __init__(self, project_dir: str | Path,
                 llm: Callable[..., str] | None = None):
        self.root = Path(project_dir).resolve()
        self.output_dir = self.root / "generated_media"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.llm = llm

    def analyze_video(self, source: str | Path) -> dict[str, Any]:
        """تحليل حاوية فيديو محليًا بلا FFmpeg ولا شبكة: مدة/أبعاد/ترميزات فقط."""
        source_s = str(source or "").strip()
        if not source_s:
            raise MediaStudyError("حدد ملف فيديو لتحليله.")
        path = Path(source_s).expanduser().resolve()
        if not path.is_file():
            raise MediaStudyError("ملف الفيديو غير موجود.")
        if path.stat().st_size > 800 * 1024 * 1024:
            raise MediaStudyError("حجم الفيديو أكبر من الحد الآمن (800 ميجابايت).")
        return analyze_video_file(path)

    def _ask(self, purpose: str, system: str, user: str, max_tokens: int = 2400) -> str:
        if not self.llm:
            raise MediaStudyError("لا يوجد نموذج نصي جاهز. تحقق من مزود LOKY ومفتاحه.")
        return str(self.llm([{"role": "system", "content": system},
                             {"role": "user", "content": user}],
                            purpose=purpose, max_tokens=max_tokens))

    read_pdf = staticmethod(_ingest_read_pdf)
    read_study_document = staticmethod(_ingest_read_study_document)
    STUDY_TEXT_EXTENSIONS = _STUDY_TEXT_EXTENSIONS
    STUDY_OFFICE_EXTENSIONS = _STUDY_OFFICE_EXTENSIONS
    STUDY_IMAGE_EXTENSIONS = _STUDY_IMAGE_EXTENSIONS

    _poll_lock = threading.Lock()
    _poll_last = 0.0
    POLLINATIONS_MIN_INTERVAL = 15.5   # الطبقة المجهولة المجانية: طلب كل 15 ثانية تقريبًا

    def _pollinations_image(self, prompt: str, aspect: str) -> bytes:
        """Free anonymous fallback (image.pollinations.ai). Quality/uptime vary and the prompt goes to a third party."""
        size = {"1:1": (1024, 1024), "16:9": (1344, 768), "9:16": (768, 1344)}.get(aspect, (1024, 1024))
        url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:1200], safe="") +
               f"?width={size[0]}&height={size[1]}&seed={uuid.uuid4().int % 10**8}&nologo=true&model=flux")
        with MediaStudyTools._poll_lock:  # serialize: parallel requests would hit the 1-per-15s limit
            wait = MediaStudyTools._poll_last + self.POLLINATIONS_MIN_INTERVAL - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                for attempt in range(2):
                    req = urllib.request.Request(url, headers={"User-Agent": "LOKY/1.0"})
                    try:
                        with urllib.request.urlopen(req, timeout=120) as resp:
                            ctype = str(resp.headers.get("Content-Type", "")).lower()
                            data = resp.read(16 * 1024 * 1024 + 1)
                    except urllib.error.HTTPError as exc:
                        if exc.code == 429 and attempt == 0:
                            time.sleep(self.POLLINATIONS_MIN_INTERVAL)
                            continue
                        raise MediaStudyError(f"الخدمة المجانية ردت برمز HTTP {exc.code}"
                                              + (" (حد الاستخدام: طلب كل 15 ثانية)" if exc.code == 429 else "")) from None
                    except Exception as exc:
                        raise MediaStudyError(f"تعذر الاتصال بالخدمة المجانية ({type(exc).__name__}).") from None
                    break
            finally:
                MediaStudyTools._poll_last = time.time()
        if not ctype.startswith("image/") or len(data) < 1024 or len(data) > 16 * 1024 * 1024:
            raise MediaStudyError("الخدمة المجانية لم ترجع صورة صالحة.")
        try:
            from PIL import Image
            import io
            with Image.open(io.BytesIO(data)) as img:
                img.load()
                out = io.BytesIO()
                img.convert("RGB").save(out, format="PNG")
            return out.getvalue()
        except Exception as exc:
            raise MediaStudyError("الصورة القادمة من الخدمة المجانية تالفة.") from exc

    # ---- image ledger (gallery + usage counter) ----
    def _ledger_file(self) -> Path:
        return self.output_dir / ".image_log.json"

    def _ledger_rows(self) -> list[dict]:
        try:
            rows = json.loads(self._ledger_file().read_text(encoding="utf-8"))
            return rows if isinstance(rows, list) else []
        except Exception:
            return []

    def _log_image(self, kind: str, prompt: str, final_prompt: str, vendor: str, model: str, path: Path) -> None:
        try:
            rows = self._ledger_rows()
            rows.append({"time": datetime.now().isoformat(timespec="seconds"), "kind": kind,
                         "prompt": str(prompt)[:500], "final_prompt": str(final_prompt)[:800],
                         "vendor": vendor, "model": model, "path": str(path)})
            self._ledger_file().write_text(json.dumps(rows[-300:], ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass  # logging must never break image creation

    def image_gallery(self, limit: int = 10) -> list[dict]:
        """Newest first; only images that still exist on disk."""
        rows = [r for r in reversed(self._ledger_rows()) if Path(r.get("path", "")).is_file()]
        return rows[:max(1, min(int(limit), 50))]

    def image_usage_text(self) -> str:
        rows = self._ledger_rows()
        if not rows:
            return "لسه ما ولّدتش صور (أو السجل فاضي)."
        now = datetime.now()
        today = [r for r in rows if str(r.get("time", "")).startswith(now.strftime("%Y-%m-%d"))]
        month = [r for r in rows if str(r.get("time", "")).startswith(now.strftime("%Y-%m"))]
        by_vendor: dict[str, int] = {}
        for r in month:
            key = f"{r.get('vendor', '?')}" + (f" ({r['model']})" if r.get("model") else "")
            by_vendor[key] = by_vendor.get(key, 0) + 1
        lines = [f"طلبات الصور المدفوعة: النهارده {len(today)} • الشهر ده {len(month)} • الإجمالي المسجّل {len(rows)}"]
        lines += [f"- {k}: {v}" for k, v in sorted(by_vendor.items(), key=lambda kv: -kv[1])]
        edits = sum(1 for r in month if r.get("kind") == "edit")
        if edits:
            lines.append(f"- منها تعديلات صور: {edits}")
        lines.append("السعر الفعلي لكل طلب حسب خطتك عند المزود (راجع صفحة الفوترة عنده)؛ هنا بنعد الطلبات بس.")
        return "\n".join(lines)

    def generate_variants(self, prompt: str, n: int = 3, aspect: str | None = None,
                          provider: str | None = None) -> tuple[list[Path], list[str]]:
        """N different takes on one request, generated in parallel. Returns (paths, errors)."""
        from concurrent.futures import ThreadPoolExecutor
        n = max(2, min(int(n), 4))
        prompt = str(prompt or "").strip()
        aspect = aspect if aspect in ("1:1", "16:9", "9:16") else self._pick_aspect(prompt)
        final = self._enhance_image_prompt(prompt)
        hints = ["", " Alternative composition and camera angle.", " Different lighting and color palette.",
                 " A more artistic, distinctive interpretation."]

        def make(i: int):
            try:
                return self.generate_image(final + hints[i], provider=provider, enhance=False, aspect=aspect,
                                           log_prompt=prompt), None
            except Exception as exc:
                return None, str(exc)

        with ThreadPoolExecutor(max_workers=n) as pool:
            results = list(pool.map(make, range(n)))
        self.last_image_errors = [e for _, e in results if e]
        return [p for p, _ in results if p], [e for _, e in results if e]

    def list_gallery(self, limit: int = 10) -> list[dict]:
        """اسم بديل لـ image_gallery (واجهة قديمة/اختبارات)."""
        return self.image_gallery(limit)

    def vendor_notice(self, vendor: str | None = None) -> str:
        """جملة قصيرة تقول للمستخدم إن الصورة اتعملت عبر خدمة مجانية خارجية (شفافية الخصوصية)."""
        vendor = vendor or getattr(self, "last_image_vendor", "")
        if vendor in ("pollinations", "free"):
            return "ℹ️ الصورة اتولدت عبر الخدمة المجانية Pollinations (وصف الصورة اتبعت لطرف خارجي، والجودة بتتغير). لإيقافها: LOKY_FREE_IMAGE_FALLBACK=0"
        return ""

    def generate_images(self, prompt: str, count: int = 1, provider: str | None = None,
                        aspect: str | None = None) -> list[Path]:
        """يولّد 1-4 صور لنفس الطلب. OpenAI يرجّع كلها في طلب واحد (n)، والباقي بنسخ متوازية مختلفة."""
        prompt = str(prompt or "").strip()
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = 1
        count = max(1, min(count, 4))
        if count == 1:
            return [self.generate_image(prompt, provider=provider, aspect=aspect)]
        if len(prompt) < 4:
            raise MediaStudyError("اكتب وصفًا للصورة بعد أمر: أنشئ صورة")
        aspect = aspect if aspect in ("1:1", "16:9", "9:16") else self._pick_aspect(prompt)
        selected = (provider or os.getenv("LOKY_IMAGE_PROVIDER", "auto")).strip().lower()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        openai_first = (selected in ("openai", "gpt-image") or (selected in ("", "auto") and openai_key and not gemini_key))
        if openai_first and openai_key:
            try:
                return self._openai_batch(prompt, count, aspect)
            except MediaStudyError:
                pass  # نكمل بالطريقة العامة (فيها باقي المزودين والاحتياطي)
        paths, errors = self.generate_variants(prompt, n=count, aspect=aspect, provider=provider)
        if not paths:
            raise MediaStudyError("تعذر توليد الصور. " + (errors[0][:600] if errors else ""))
        return paths

    def _openai_batch(self, prompt: str, count: int, aspect: str) -> list[Path]:
        from PIL import Image
        key = os.getenv("OPENAI_API_KEY", "").strip()
        quality = os.getenv("LOKY_IMAGE_QUALITY", "high").strip().lower() or "high"
        size = {"1:1": "1024x1024", "16:9": "1536x1024", "9:16": "1024x1536"}[aspect]
        final_prompt = self._enhance_image_prompt(prompt)
        self.last_image_prompt = final_prompt
        last: Exception | None = None
        for model in self._openai_models():
            try:
                data = self._post_json("https://api.openai.com/v1/images/generations", {
                    "model": model, "prompt": final_prompt, "size": size, "quality": quality,
                    "output_format": "png", "n": count}, {"Authorization": "Bearer " + key})
            except MediaStudyError as exc:
                last, msg = exc, str(exc)
                if "HTTP 404" in msg or "HTTP 400" in msg or ("HTTP 403" in msg and "verif" in msg.lower()):
                    continue
                raise
            rows = [r.get("b64_json") for r in (data.get("data") or []) if isinstance(r, dict) and r.get("b64_json")]
            if not rows:
                last = MediaStudyError("استجابة OpenAI لم تتضمن صورة.")
                continue
            out: list[Path] = []
            for encoded in rows[:count]:
                raw = self._decode_image_b64(encoded)
                target = self.output_dir / f"image_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.png"
                target.write_bytes(raw)
                try:
                    with Image.open(target) as check:
                        check.verify()
                except Exception:
                    target.unlink(missing_ok=True)
                    continue
                self._log_image("generate", prompt, final_prompt, "openai", model, target)
                out.append(target)
            if out:
                self._record_image_status(True)
                self.last_image_vendor, self.last_image_model = "openai", model
                return out
            last = MediaStudyError("الصور الناتجة تالفة.")
        raise last or MediaStudyError("استجابة OpenAI لم تتضمن صورة.")

    # ---- shared provider helpers (Gemini / OpenAI) ----
    GEMINI_IMAGE_MODELS = ["gemini-3.1-flash-image", "gemini-3-pro-image", "gemini-3.1-flash-lite-image",
                           "gemini-2.5-flash-image"]
    OPENAI_IMAGE_MODELS = ["gpt-image-2.5-flare", "gpt-image-2", "gpt-image-1.5", "gpt-image-1-mini"]
    OPENAI_EDIT_MODELS = ["gpt-image-2.5-sunburst", "gpt-image-2", "gpt-image-1.5", "gpt-image-1-mini"]

    @classmethod
    def _gemini_models(cls) -> list[str]:
        custom = os.getenv("LOKY_GEMINI_IMAGE_MODEL", "").strip()
        return [custom] if custom else list(cls.GEMINI_IMAGE_MODELS)

    @classmethod
    def _openai_models(cls, edit: bool = False) -> list[str]:
        custom = os.getenv("LOKY_OPENAI_IMAGE_MODEL", "").strip()
        if custom:
            return [custom]
        return list(cls.OPENAI_EDIT_MODELS if edit else cls.OPENAI_IMAGE_MODELS)

    @staticmethod
    def _extract_gemini_image(data: dict[str, Any]) -> tuple[str | None, str]:
        """Return (base64 image or None, human-readable reason when there is none)."""
        encoded, notes = None, []
        feedback = data.get("promptFeedback") or {}
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            notes.append(f"رفض المزود الطلب ({feedback['blockReason']})")
        for cand in data.get("candidates") or []:
            if not isinstance(cand, dict):
                continue
            reason = cand.get("finishReason")
            if reason and reason not in ("STOP", "MAX_TOKENS"):
                notes.append(f"finishReason={reason}")
            for part in (cand.get("content") or {}).get("parts") or []:
                if not isinstance(part, dict) or part.get("thought"):
                    continue
                inline = part.get("inlineData") or part.get("inline_data") or {}
                if isinstance(inline, dict) and inline.get("data"):
                    encoded = inline["data"]  # keep the LAST final image part
                elif part.get("text"):
                    notes.append(str(part["text"])[:200])
        return encoded, " ".join(notes)

    @staticmethod
    def _decode_image_b64(encoded: str) -> bytes:
        cleaned = re.sub(r"\s+", "", str(encoded or ""))
        if cleaned.startswith("data:") and "," in cleaned:
            cleaned = cleaned.split(",", 1)[1]
        cleaned += "=" * (-len(cleaned) % 4)
        try:
            return base64.b64decode(cleaned)
        except Exception:
            try:
                return base64.urlsafe_b64decode(cleaned)
            except Exception as exc:
                raise MediaStudyError("بيانات الصورة القادمة من المزود غير صالحة.") from exc

    def _gemini_image_call(self, key: str, parts: list[dict[str, Any]],
                           configs: list[dict[str, Any]]) -> tuple[str, str]:
        """Try each Gemini image model/config until one returns a picture. Returns (base64, model)."""
        last: Exception | None = None
        reason = ""
        # آخر محاولة: لو النموذج رفض TEXT+IMAGE نجرّب IMAGE فقط (والعكس هو الافتراضي الرسمي)
        attempts = list(configs) + [{"responseModalities": ["IMAGE"]}]
        for model in self._gemini_models():
            for cfg in attempts:
                gen: dict[str, Any] = {"responseModalities": ["TEXT", "IMAGE"]}
                gen.update(cfg)
                # المفتاح في الهيدر (مش في الرابط) عشان ما يظهرش في السجلات ولا رسائل الأخطاء
                url = ("https://generativelanguage.googleapis.com/v1beta/models/" + urllib.parse.quote(model, safe="")
                       + ":generateContent")
                try:
                    data = self._post_json(url, {"contents": [{"parts": parts}], "generationConfig": gen},
                                           {"x-goog-api-key": key})
                except MediaStudyError as exc:
                    last, msg = exc, str(exc)
                    if "HTTP 400" in msg:
                        continue  # unsupported option for this model: try a simpler config
                    if any(f"HTTP {c}" in msg for c in (404, 429, 500, 502, 503, 504)) or "تعذر الاتصال" in msg:
                        break  # unknown model / quota / overload: try the next model
                    raise
                encoded, why = self._extract_gemini_image(data)
                if encoded:
                    return encoded, model
                reason = why or reason
                break  # the model answered without a picture: another config will not help
        if last is not None:
            raise last
        raise MediaStudyError(reason or "استجابة مزود الصور لم تتضمن ملف صورة.")

    @staticmethod
    def _post_multipart(url: str, fields: dict[str, str], files: dict[str, tuple[str, bytes, str]],
                        headers: dict[str, str]) -> dict[str, Any]:
        boundary = "----loky" + uuid.uuid4().hex
        chunks: list[bytes] = []
        for name, value in fields.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
        for name, (filename, content, ctype) in files.items():
            chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                           f'Content-Type: {ctype}\r\n\r\n').encode("utf-8") + content + b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
        request = urllib.request.Request(url, data=b"".join(chunks), method="POST", headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "LOKY/1.0", **headers})
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                raw = response.read(35 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read(900).decode("utf-8", "replace")
            except Exception:
                detail = ""
            raise MediaStudyError(f"خدمة التوليد ردت برمز HTTP {exc.code}: {detail[:350]}") from None
        except Exception as exc:
            raise MediaStudyError(f"تعذر الاتصال بخدمة التوليد ({type(exc).__name__}).") from None
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise MediaStudyError("خدمة التوليد أرجعت JSON غير صالح.") from None
        if not isinstance(data, dict):
            raise MediaStudyError("استجابة خدمة التوليد غير متوقعة.")
        return data

    @staticmethod
    def _friendly_provider_error(vendor: str, msg: str) -> str:
        if vendor in ("pollinations", "free"):
            return msg
        if "HTTP 429" in msg:
            return ("تجاوزت حصة الاستخدام (Quota 429). نماذج الصور في Gemini غالبًا تحتاج تفعيل الفوترة "
                    "(Billing) في Google AI Studio، أو انتظر تجديد الحصة، أو استخدم OPENAI_API_KEY.")
        if "HTTP 401" in msg or "HTTP 403" in msg:
            return "المفتاح مرفوض أو بلا صلاحية لتوليد الصور. تحقق من المفتاح في .env."
        return msg

    def edit_image(self, image_path: str | Path, instruction: str) -> Path:
        """Edit an existing image (e.g. «شيل الخلفية»).

        Order: Gemini -> OpenAI (images/edits) -> local Pillow edit for simple instructions
        (black & white, rotate, brightness, resize ...). ``last_edit_note`` says which one worked.
        """
        import io
        from PIL import Image
        self.last_edit_note = ""
        instruction = str(instruction or "").strip()
        if len(instruction) < 4:
            raise MediaStudyError("اكتب التعديل المطلوب بعد أمر التعديل.")
        if len(instruction) > 1500:
            raise MediaStudyError("وصف التعديل طويل جدًا (الحد 1500 حرف).")
        source = Path(image_path).expanduser().resolve()
        if not source.is_file() or source.stat().st_size > 20 * 1024 * 1024:
            raise MediaStudyError("ملف الصورة غير موجود أو أكبر من 20MB.")
        try:
            with Image.open(source) as img:
                img.load()
                img.thumbnail((2048, 2048))
                has_alpha = img.mode in ("RGBA", "LA", "P") and (
                    img.mode != "P" or "transparency" in img.info)
                buf = io.BytesIO()
                (img.convert("RGBA") if has_alpha else img.convert("RGB")).save(
                    buf, format="PNG" if has_alpha else "JPEG", **({} if has_alpha else {"quality": 92}))
        except Exception as exc:
            raise MediaStudyError("تعذر قراءة الصورة. تأكد إنها PNG/JPG/WEBP صالحة.") from exc
        mime = "image/png" if has_alpha else "image/jpeg"
        payload = buf.getvalue()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        text = ("Edit the provided image as follows: " + instruction +
                ". Keep everything else unchanged (same subject, framing and style). Do not add text, logos "
                "or watermarks unless explicitly asked.")
        errors: list[str] = []
        raw: bytes | None = None
        used_vendor, used_model = "", ""

        if gemini_key:
            size_tier = os.getenv("LOKY_IMAGE_SIZE", "2K").strip().upper() or "2K"
            try:
                encoded, used_model = self._gemini_image_call(
                    gemini_key,
                    [{"text": text}, {"inlineData": {"mimeType": mime, "data": base64.b64encode(payload).decode()}}],
                    [{"imageConfig": {"imageSize": size_tier}}, {}])
                raw, used_vendor = self._decode_image_b64(encoded), "gemini"
            except MediaStudyError as exc:
                errors.append("gemini: " + self._friendly_provider_error("gemini", str(exc)))
        if raw is None and openai_key:
            try:
                raw, used_model = self._openai_edit(openai_key, payload, mime, text)
                used_vendor = "openai"
            except MediaStudyError as exc:
                errors.append("openai: " + self._friendly_provider_error("openai", str(exc)))

        if raw is None:
            # Cloud editing is unavailable or failed: try a real local edit for simple requests.
            try:
                path, done = local_edit_image(source, instruction, self.output_dir)
            except MediaStudyError as local_exc:
                reason = " | ".join(errors)
                if not (gemini_key or openai_key):
                    reason = ("التعديل الذكي (إزالة خلفية/تغيير عناصر…) يحتاج GEMINI_API_KEY أو OPENAI_API_KEY في .env. "
                              "ولسه تقدر تعدّل محليًا بأوامر بسيطة: أبيض وأسود، تدوير، قلب، سطوع، تباين، تشبع، "
                              "تغبيش، حدّة، تكبير/تصغير، قص مربع.")
                msg = "تعذر تعديل الصورة. " + (reason or "الاستجابة لم تتضمن صورة (ربما رفض المزود الطلب).")
                self._record_image_status(False, msg)
                if errors:
                    msg += " — والتعديل المحلي: " + str(local_exc)
                raise MediaStudyError(msg[:900]) from None
            self.last_edit_note = ("اتعدّلت محليًا على جهازك (" + "، ".join(done) + ")"
                                   + (" لأن التعديل السحابي فشل: " + errors[0][:160] if errors else ""))
            self._log_image("edit", instruction, "local: " + ", ".join(done), "local", "pillow", path)
            return path

        target = self.output_dir / f"image_edit_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.png"
        target.write_bytes(raw)
        try:
            with Image.open(target) as check:
                check.verify()
        except Exception as exc:
            target.unlink(missing_ok=True)
            self._record_image_status(False, "الصورة الناتجة تالفة.")
            raise MediaStudyError("الصورة الناتجة تالفة.") from exc
        self._record_image_status(True)
        self._log_image("edit", instruction, text, used_vendor, used_model, target)
        return target

    def _openai_edit(self, key: str, payload: bytes, mime: str, prompt: str) -> tuple[bytes, str]:
        last: Exception | None = None
        ext = "png" if mime == "image/png" else "jpg"
        for model in self._openai_models(edit=True):
            try:
                data = self._post_multipart(
                    "https://api.openai.com/v1/images/edits",
                    {"model": model, "prompt": prompt, "n": "1"},
                    {"image": (f"image.{ext}", payload, mime)},
                    {"Authorization": "Bearer " + key})
            except MediaStudyError as exc:
                last, msg = exc, str(exc)
                if "HTTP 404" in msg or "HTTP 400" in msg or ("HTTP 403" in msg and "verif" in msg.lower()):
                    continue
                raise
            rows = data.get("data") or [{}]
            encoded = rows[0].get("b64_json") if isinstance(rows[0], dict) else None
            if encoded:
                return self._decode_image_b64(encoded), model
            last = MediaStudyError("استجابة OpenAI لم تتضمن صورة.")
        raise last or MediaStudyError("استجابة OpenAI لم تتضمن صورة.")

    @staticmethod
    def _pick_aspect(text: str) -> str:
        t = str(text or "").lower()
        if re.search(r"9\s*:\s*16|طولي|بورتريه|portrait|ستوري|story|ريلز|reel|بوستر|poster|هاتف|موبايل", t):
            return "9:16"
        if re.search(r"16\s*:\s*9|عرضي|واسع|landscape|بانوراما|panorama|خلفية|wallpaper|سينمائ|banner|بانر|يوتيوب|thumbnail", t):
            return "16:9"
        return "1:1"

    def _enhance_image_prompt(self, prompt: str) -> str:
        """Turn a short (often Arabic) request into a rich English prompt. Falls back to the original."""
        if not self.llm or len(prompt) > 1500:
            return prompt
        try:
            better = self._ask(
                "image_prompt",
                "You are a world-class prompt engineer for state-of-the-art image generators. "
                "Rewrite the user's request (it may be Arabic) as ONE detailed English prompt: subject and its "
                "details, composition and framing, camera/lens or art medium, lighting, color palette, mood, "
                "background, style, level of detail. Keep EVERY explicit requirement of the user and do not "
                "change the subject. If the image must contain text, keep that text verbatim inside double "
                "quotes with exact spelling (copy Arabic text exactly as written). Do not add text, logos or "
                "watermarks that were not requested. Output only the prompt, max 180 words.",
                prompt, max_tokens=500).strip().strip('"')
            if 20 <= len(better) <= 2500:
                return better
        except Exception:
            pass
        return prompt

    def _record_image_status(self, ok: bool, detail: str = "") -> None:
        try:
            path = self.output_dir / ".last_image_status.json"
            path.write_text(json.dumps({"ok": ok, "time": datetime.now().isoformat(timespec="seconds"),
                                        "detail": detail[:600]}, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def _free_fallback_enabled() -> bool:
        return os.getenv("LOKY_FREE_IMAGE_FALLBACK", "1").strip().lower() in ("1", "true", "yes", "on", "نعم")

    def image_status_text(self) -> str:
        """Human-readable image-provider status for the status command."""
        gem = bool(os.getenv("GEMINI_API_KEY", "").strip())
        oai = bool(os.getenv("OPENAI_API_KEY", "").strip())
        rows = ["توليد الصور:",
                f"- Gemini: {'المفتاح موجود' if gem else 'غير مضبوط'}",
                f"- OpenAI: {'المفتاح موجود' if oai else 'غير مضبوط'}",
                f"- المزود المختار: {os.getenv('LOKY_IMAGE_PROVIDER', 'auto')}",
                "- الاحتياطي المجاني (Pollinations): " +
                ("مفعّل (قد يُرسل وصف الصورة لمزود خارجي؛ LOKY_FREE_IMAGE_FALLBACK=0 لإيقافه)"
                 if self._free_fallback_enabled() else "متوقف (LOKY_FREE_IMAGE_FALLBACK=1 لتفعيله)")]
        try:
            info = json.loads((self.output_dir / ".last_image_status.json").read_text(encoding="utf-8"))
            rows.append(f"- آخر محاولة ({info.get('time', '?')}): " +
                        ("نجحت" if info.get("ok") else "فشلت — " + str(info.get("detail", ""))[:300]))
        except Exception:
            rows.append("- لا توجد محاولة سابقة")
        return "\n".join(rows)

    def generate_image(self, prompt: str, provider: str | None = None,
                       enhance: bool = True, aspect: str | None = None,
                       use_cache: bool = False, log_prompt: str | None = None) -> Path:
        prompt = str(prompt or "").strip()
        if len(prompt) < 4:
            raise MediaStudyError("اكتب وصفًا للصورة بعد أمر: أنشئ صورة")
        if len(prompt) > 8000:
            raise MediaStudyError("وصف الصورة طويل جدًا (الحد 8000 حرف).")
        aspect = aspect if aspect in ("1:1", "16:9", "9:16") else self._pick_aspect(prompt)
        final_prompt = self._enhance_image_prompt(prompt) if enhance else prompt
        self.last_image_prompt = final_prompt
        quality = os.getenv("LOKY_IMAGE_QUALITY", "high").strip().lower() or "high"
        size_tier = os.getenv("LOKY_IMAGE_SIZE", "2K").strip().upper() or "2K"

        cache_file = None
        if use_cache:
            import hashlib
            digest = hashlib.sha256(f"{final_prompt}|{aspect}|{size_tier}|{quality}".encode("utf-8")).hexdigest()[:32]
            cache_file = self.output_dir / ".image_cache" / f"{digest}.png"
            if cache_file.is_file():
                copy = self.output_dir / f"image_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.png"
                shutil.copyfile(cache_file, copy)
                return copy  # same request again: no new paid call

        selected = (provider or os.getenv("LOKY_IMAGE_PROVIDER", "auto")).strip().lower()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        choices = ([selected] if selected not in ("", "auto") else
                   (["gemini"] if gemini_key else []) + (["openai"] if openai_key else []))
        free_on = self._free_fallback_enabled()
        if free_on and not any(v in ("pollinations", "free") for v in choices):
            choices.append("pollinations")  # احتياطي مجاني لما المزود المدفوع يرفض أو الحصة تخلص (V5: مفعّل افتراضيًا)
        if selected in ("", "auto") and not choices:
            raise MediaStudyError("توليد الصور يحتاج GEMINI_API_KEY أو OPENAI_API_KEY في ملف .env. مفتاح Groq النصي وحده لا يوفّر توليد صور.")
        if selected in ("openai", "gpt-image") and not openai_key:
            raise MediaStudyError("ضع OPENAI_API_KEY في .env لتوليد الصور عبر OpenAI.")
        if selected in ("gemini", "google") and not gemini_key:
            raise MediaStudyError("ضع GEMINI_API_KEY في .env لتوليد الصور عبر Gemini.")

        errors = []
        used_model = ""
        for vendor in choices:
            try:
                encoded = None
                if vendor in ("openai", "gpt-image"):
                    size = {"1:1": "1024x1024", "16:9": "1536x1024", "9:16": "1024x1536"}[aspect]
                    last: Exception | None = None
                    for model in self._openai_models():
                        try:
                            data = self._post_json("https://api.openai.com/v1/images/generations", {
                                "model": model, "prompt": final_prompt, "size": size, "quality": quality,
                                "output_format": "png", "n": 1,
                            }, {"Authorization": "Bearer " + openai_key})
                        except MediaStudyError as exc:
                            last, msg = exc, str(exc)
                            if "HTTP 404" in msg or "HTTP 400" in msg or ("HTTP 403" in msg and "verif" in msg.lower()):
                                continue  # model unknown/retired/not enabled for this account: try the next
                            raise
                        rows = data.get("data") or [{}]
                        encoded = rows[0].get("b64_json") if isinstance(rows[0], dict) else None
                        if encoded:
                            used_model = model
                            break
                        last = MediaStudyError("استجابة OpenAI لم تتضمن صورة.")
                    if encoded is None and last:
                        raise last
                elif vendor in ("gemini", "google"):
                    ratio = {"aspectRatio": aspect}
                    configs = [{"imageConfig": {**ratio, "imageSize": size_tier}}, {"imageConfig": ratio},
                               {"responseFormat": {"image": {**ratio, "imageSize": size_tier}}}, {}]
                    encoded, used_model = self._gemini_image_call(gemini_key, [{"text": final_prompt}], configs)
                elif vendor in ("pollinations", "free"):
                    encoded = base64.b64encode(self._pollinations_image(final_prompt, aspect)).decode()
                    used_model = "flux"
                else:
                    raise MediaStudyError("مزود الصور غير مدعوم. استخدم auto أو openai أو gemini أو pollinations.")
                if not encoded:
                    raise MediaStudyError("استجابة مزود الصور لم تتضمن ملف صورة.")
                raw = self._decode_image_b64(encoded)
                if len(raw) < 1024 or len(raw) > 25 * 1024 * 1024:
                    raise MediaStudyError("حجم الصورة الناتجة غير متوقع.")
                name = f"image_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.png"
                target = self.output_dir / name
                target.write_bytes(raw)
                # Verify content with Pillow instead of trusting the extension.
                try:
                    from PIL import Image
                    with Image.open(target) as img:
                        img.verify()
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    raise MediaStudyError("الصورة الناتجة تالفة أو ليست PNG صالحًا.") from exc
                if cache_file is not None:
                    try:
                        cache_file.parent.mkdir(exist_ok=True)
                        shutil.copyfile(target, cache_file)
                    except Exception:
                        pass
                self._record_image_status(True)
                self._log_image("generate", log_prompt or prompt, final_prompt, vendor, used_model, target)
                self.last_image_vendor, self.last_image_model = vendor, used_model
                return target
            except Exception as exc:
                msg = self._friendly_provider_error(vendor, str(exc))
                errors.append(f"{vendor}: {msg}")
        hint = ""
        if not free_on and not any(v in ("pollinations", "free") for v in choices):
            hint = (" — لو عايز بديل مجاني (الوصف بيتبعت لخدمة خارجية) ضع LOKY_FREE_IMAGE_FALLBACK=1 في .env"
                    + (" أو استخدم GEMINI_API_KEY/OPENAI_API_KEY." if not (gemini_key or openai_key) else "."))
        elif not (gemini_key or openai_key):
            hint = " — ولجودة وثبات أعلى ضع GEMINI_API_KEY أو OPENAI_API_KEY في ملف .env."
        self._record_image_status(False, " | ".join(errors) + hint)
        raise MediaStudyError(("تعذر توليد الصورة. " + " | ".join(errors))[:900] + hint)

    @staticmethod
    def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json",
                                    "User-Agent": "LOKY/1.0", **headers}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                raw = response.read(35 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            try: detail = exc.read(900).decode("utf-8", "replace")
            except Exception: detail = ""
            raise MediaStudyError(f"خدمة التوليد ردت برمز HTTP {exc.code}: {detail[:350]}") from None
        except Exception as exc:
            raise MediaStudyError(f"تعذر الاتصال بخدمة التوليد ({type(exc).__name__}).") from None
        try: data = json.loads(raw.decode("utf-8"))
        except Exception: raise MediaStudyError("خدمة التوليد أرجعت JSON غير صالح.") from None
        if not isinstance(data, dict): raise MediaStudyError("استجابة خدمة التوليد غير متوقعة.")
        return data

    def transcribe_video(self, source: str | Path, language: str = "auto") -> tuple[str, str]:
        """Transcribe a local audio/video file or a single public video URL."""
        source_s = str(source or "").strip()
        if not source_s:
            raise MediaStudyError("حدد رابط فيديو أو أرفق ملف فيديو/صوت.")
        temp_dir = Path(tempfile.mkdtemp(prefix="loky_media_", dir=str(self.output_dir)))
        media_path: Path | None = None
        cleanup_temp = True
        try:
            if source_s.startswith(("https://", "http://")):
                # Do not pass arbitrary non-web schemes to yt-dlp.
                parsed = urllib.parse.urlparse(source_s)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise MediaStudyError("الرابط غير صالح.")
                try:
                    import yt_dlp
                except ImportError as exc:
                    raise MediaStudyError("تلخيص روابط الفيديو يحتاج yt-dlp. ثبّت: pip install yt-dlp") from exc
                opts = {"format": "bestaudio/best", "outtmpl": str(temp_dir / "source.%(ext)s"),
                        "noplaylist": True, "quiet": True, "no_warnings": True, "restrictfilenames": True,
                        "max_filesize": 800 * 1024 * 1024, "socket_timeout": 25, "retries": 2}
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(source_s, download=True)
                        media_path = Path(ydl.prepare_filename(info))
                    if not media_path.exists():
                        candidates = [p for p in temp_dir.iterdir() if p.is_file()]
                        media_path = candidates[0] if candidates else None
                except Exception as exc:
                    raise MediaStudyError(f"تعذر تنزيل الصوت من الرابط: {str(exc)[:450]}") from None
            else:
                media_path = Path(source_s).expanduser().resolve()
                cleanup_temp = False
                if not media_path.is_file():
                    raise MediaStudyError("ملف الفيديو/الصوت غير موجود.")
                if media_path.stat().st_size > 800 * 1024 * 1024:
                    raise MediaStudyError("حجم الفيديو أكبر من الحد الآمن (800 ميجابايت).")
            if not media_path or not media_path.is_file():
                raise MediaStudyError("لم يتم العثور على ملف الصوت بعد التنزيل.")
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise MediaStudyError("تفريغ الفيديو يحتاج faster-whisper. ثبّت requirements.txt.") from exc
            model_name = os.getenv("LOKY_WHISPER_MODEL", "small")
            device = os.getenv("LOKY_WHISPER_DEVICE", "cpu")
            compute = os.getenv("LOKY_WHISPER_COMPUTE_TYPE", "int8" if device == "cpu" else "float16")
            try:
                model = WhisperModel(model_name, device=device, compute_type=compute)
            except Exception:
                model = WhisperModel("base", device="cpu", compute_type="int8")
            lang = None if language in ("", "auto", "تلقائي") else language
            try:
                segments, info = model.transcribe(str(media_path), language=lang, beam_size=5,
                                                  vad_filter=True, condition_on_previous_text=False)
                lines = []
                for seg in segments:
                    if getattr(seg, "no_speech_prob", 0) > .8:
                        continue
                    start = max(0, int(float(seg.start)))
                    stamp = f"[{start // 3600:02d}:{(start % 3600) // 60:02d}:{start % 60:02d}]"
                    text = str(seg.text or "").strip()
                    if text:
                        lines.append(f"{stamp} {text}")
            except Exception as exc:
                raise MediaStudyError(f"تعذر تفريغ الصوت: {type(exc).__name__}: {exc}") from None
            transcript = "\n".join(lines).strip()
            if len(transcript) < 30:
                raise MediaStudyError("لم أستطع استخراج كلام واضح من الفيديو. تحقق من الصوت واللغة.")
            return transcript[:120000], str(getattr(info, "language", lang or "unknown"))
        finally:
            if cleanup_temp:
                shutil.rmtree(temp_dir, ignore_errors=True)

    def summarize_transcript(self, transcript: str, title: str = "محاضرة") -> str:
        text = str(transcript or "").strip()
        if len(text) < 40:
            raise MediaStudyError("نص المحاضرة قصير جدًا للتلخيص.")
        if not self.llm:
            # Source-preserving fallback for offline mode.
            sentences = [x.strip() for x in re.split(r"(?<=[.!؟])\s+|\n+", text) if len(x.strip()) > 35]
            return "\n".join("• " + x for x in sentences[:15]) or text[:2500]
        chunks = [text[i:i + 9500] for i in range(0, len(text), 9500)]
        partials = []
        for idx, chunk in enumerate(chunks, 1):
            partials.append(self._ask("study_summary",
                "أنت مساعد دراسي دقيق. لخّص المقطع دون إضافة معلومات غير موجودة، واحتفظ بالتعريفات والقوانين والأمثلة والأوقات الزمنية. استخدم العربية الواضحة.",
                f"المحاضرة: {title}\nالمقطع {idx}/{len(chunks)}:\n{chunk}", 1800))
        if len(partials) == 1:
            combined = partials[0]
        else:
            combined = self._ask("study_summary",
                "ادمج الملخصات الجزئية في مذكرة واحدة بلا تكرار. لا تسقط التفاصيل المهمة. نظّم: الفكرة العامة، المفاهيم، القوانين والخطوات، أمثلة، نقاط مرشحة للامتحان، وأسئلة مراجعة. لا تضف معلومات غير مذكورة.",
                "\n\n".join(f"ملخص الجزء {i+1}:\n{x}" for i, x in enumerate(partials)), 2800)
        return combined.strip()

    def create_exam_pdfs(self, title: str, quiz: dict[str, Any]) -> tuple[Path, Path]:
        questions = quiz.get("questions", [])
        exam_sections: list[tuple[str, str]] = []
        for i, q in enumerate(questions, 1):
            qtype = q.get("type", "mcq")
            labels = {"mcq": "اختيار من متعدد", "multi_select": "اختر كل الإجابات الصحيحة",
                      "short_answer": "إجابة قصيرة", "fill_blank": "أكمل العبارة", "true_false": "صح أم خطأ",
                      "ordering": "ترتيب البنود", "matching": "توصيل"}
            rows = [f"{i}. {q.get('question', '')}", f"النوع: {labels.get(qtype, qtype)}"]
            for idx, option in enumerate(q.get("options", [])):
                rows.append(f"{'أبجدوهـ'[idx] if idx < 6 else idx + 1}) {option}")
            if qtype == "true_false":
                rows.append("أ) صح     ب) خطأ")
            elif qtype == "ordering":
                items, order = q.get("items", []), q.get("display_order", [])
                rows += [f"{k}) {items[d]}" for k, d in enumerate(order, 1) if d < len(items)]
            elif qtype == "matching":
                rows += [f"{k}) {left}" for k, left in enumerate(q.get("lefts", []), 1)]
                rights = q.get("rights", [])
                if rights:
                    rows.append("العمود الثاني: " + " | ".join(f"{k}) {r}" for k, r in enumerate(rights, 1)))
            elif not q.get("options"):
                rows.append("الإجابة: __________________________________________________")
            exam_sections.append((f"السؤال {i}", "\n".join(rows)))
        exam_sections.append(("تعليمات", "أجب عن كل الأسئلة، ثم راجع إجاباتك باستخدام مفتاح الإجابة المنفصل."))
        exam_path = create_pdf(self.root, f"امتحان_{title}", exam_sections,
                               filename=f"exam_{quiz.get('id','new')}.pdf")
        key_sections = []
        for i, q in enumerate(questions, 1):
            answer = q.get("answer", "")
            if q.get("options") and isinstance(q.get("correct_index"), int):
                idx = int(q["correct_index"])
                choice = "أ ب ج د هـ و".split()[idx] if idx < 6 else str(idx + 1)
                answer = f"{choice}) {q.get('options', [])[idx]}"
            elif q.get("options") and isinstance(q.get("correct_indices"), list):
                answer = "، ".join(str(q.get("options", [])[idx]) for idx in q["correct_indices"])
            elif q.get("type") == "true_false" and isinstance(q.get("correct_boolean"), bool):
                answer = "صح" if q["correct_boolean"] else "خطأ"
            key_sections.append((f"السؤال {i} — الإجابة", str(answer) + ("\nالتوضيح: " + str(q.get("explanation", "")) if q.get("explanation") else "")))
        key_path = create_pdf(self.root, f"مفتاح_إجابة_{title}", key_sections,
                              filename=f"answer_key_{quiz.get('id','new')}.pdf")
        return exam_path, key_path

    def create_pdf(self, project_dir: str | Path | None, title: str,
                   sections: Iterable[tuple[str, str]], **kwargs: Any) -> Path:
        """Method form of the module-level ``create_pdf``.

        main.py's study workers call ``media_tools.create_pdf(BASE_DIR, title, sections)``.
        The function only existed at module level, so every PDF-producing study tool
        (study guide, glossary, formula sheet, mind map, flashcards, due review, plan)
        failed with AttributeError. Empty section lists get a placeholder so the
        PDF writer never receives nothing to render.
        """
        rows = [(str(h), str(b)) for h, b in sections if str(h).strip() or str(b).strip()]
        if not rows:
            rows = [("ملاحظة", "لا يوجد محتوى متاح لهذا الملف حاليًا.")]
        return create_pdf(project_dir or self.root, title, rows, **kwargs)

    @staticmethod
    def _split_chunks(text: str, parts: int) -> list[str]:
        """Split text into up to ``parts`` chunks at paragraph (or line) boundaries."""
        units = [u.strip("\n") for u in re.split(r"\n\s*\n", text) if u.strip()]
        if len(units) < parts:
            units = [u for u in text.splitlines() if u.strip()]
        parts = max(1, min(parts, len(units)))
        size = -(-len(units) // parts)  # ceil
        return ["\n\n".join(units[i:i + size]) for i in range(0, len(units), size)] or [text]

    def _image_provider_ready(self) -> bool:
        return bool(os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip())

    def _image_prompts(self, title: str, content: str, count: int) -> list[str]:
        """Ask the text model for short image prompts about the content (fallback: from title)."""
        suffix = " No text, no letters, no numbers, no captions."
        variants = ["Wide overview scene.", "Close-up of one key detail.",
                    "Simple clear diagram style.", "A real-world everyday example.",
                    "Cross-section or inside view."]
        fallback = [f"Clean, colorful educational illustration about: {title}. {v}{suffix}" for v in variants]
        if not self.llm or not str(content or "").strip():
            return fallback[:count]
        try:
            raw = self._ask(
                "pdf_images",
                "You write prompts for an image generator. Reply ONLY with a JSON array of "
                f"{count} short English prompts (max 40 words each). Each prompt must describe a "
                "different clear educational illustration of a key idea in the content. "
                "Images must contain NO text, letters, numbers or labels.",
                f"Title: {title}\n\nContent:\n{str(content)[:6000]}", max_tokens=700)
            match = re.search(r"\[.*\]", raw, re.S)
            items = json.loads(match.group(0)) if match else []
            prompts = [str(x).strip() for x in items if str(x).strip()][:count]
            if prompts:
                return [p + suffix for p in prompts]
        except Exception:
            pass
        return fallback[:count]

    def create_content_pdf(self, title: str, content: str,
                           images: Iterable[str | Path] = (), auto_images: int | None = None) -> Path:
        """Create a PDF and, by default, illustrate it with images LOKY generates about the content.

        auto_images: None = automatic (LOKY_PDF_AUTO_IMAGES, default 3, only when an image
        provider key exists, the text is long enough and privacy mode allows cloud calls);
        0 = no images; N = exactly N (max 5, errors are reported in ``last_image_errors``).
        """
        user_images = list(images)
        generated: list[Path] = []
        self.last_image_errors: list[str] = []
        text = str(content or "")
        if auto_images is None:
            try:
                default_n = int(os.getenv("LOKY_PDF_AUTO_IMAGES", "3"))
            except ValueError:
                default_n = 3
            auto_images = (default_n if getattr(self, "auto_images_enabled", True)
                           and not user_images and len(text.strip()) >= 200
                           and self._image_provider_ready() else 0)
        auto_images = max(0, min(int(auto_images or 0), 5))
        if auto_images:
            from concurrent.futures import ThreadPoolExecutor
            prompts = self._image_prompts(title, text, auto_images)
            try:
                workers = max(1, min(int(os.getenv("LOKY_PDF_IMAGE_PARALLEL", "3")), len(prompts)))
            except ValueError:
                workers = 3

            def make(prompt):
                try:
                    return self.generate_image(prompt, enhance=False, aspect="16:9", use_cache=True), None
                except Exception as exc:
                    return None, str(exc)

            with ThreadPoolExecutor(max_workers=workers) as pool:
                for path, error in pool.map(make, prompts):  # الترتيب محفوظ
                    if path:
                        generated.append(path)
                    elif error:
                        self.last_image_errors.append(error)
        if not text.strip() and not generated and not user_images:
            raise MediaStudyError("لا يوجد محتوى لتحويله إلى PDF.")
        if not text.strip():
            return create_pdf(self.root, title, [], images=user_images + generated)
        # Put each generated image after the paragraph group it illustrates.
        chunks = self._split_chunks(text, max(1, len(generated))) if generated else [text]
        has_own_title = text.lstrip().startswith("#")  # الرد عنده عنوانه، فلا نضيف «المحتوى»
        sections = [("المحتوى" if i == 0 and not has_own_title else "", chunk) for i, chunk in enumerate(chunks)]
        section_images = {i: [img] for i, img in enumerate(generated[:len(chunks)])}
        leftover = generated[len(chunks):]
        return create_pdf(self.root, title, sections, images=user_images + leftover,
                          section_images=section_images)


    def create_mind_map_svg(self, title: str, mind_map: dict[str, Any]) -> Path:
        """Render a portable, offline SVG mind map from validated study concepts."""
        root_label = str(mind_map.get("root") or title or "خريطة ذهنية")[:120]
        nodes = [x for x in mind_map.get("nodes", []) if isinstance(x, dict) and str(x.get("label", "")).strip()][:16]
        width, height = 1400, 900
        cx, cy = width // 2, height // 2
        radius_x, radius_y = 490, 310
        positions = []
        count = max(1, len(nodes))
        for index, node in enumerate(nodes):
            angle = (-90 + index * 360 / count) * 3.141592653589793 / 180
            positions.append((cx + radius_x * __import__("math").cos(angle),
                              cy + radius_y * __import__("math").sin(angle)))
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                 '<rect width="100%" height="100%" fill="#f5f8fc"/>',
                 '<style>text{font-family:Tahoma,Arial,sans-serif;fill:#16324f}.root{font-size:34px;font-weight:bold;fill:#fff}.node{font-size:21px;font-weight:600}.edge{stroke:#8aa3bd;stroke-width:4;opacity:.8}</style>']
        for px, py in positions:
            parts.append(f'<line class="edge" x1="{cx}" y1="{cy}" x2="{px:.1f}" y2="{py:.1f}"/>')
        parts.append(f'<rect x="{cx-180}" y="{cy-70}" width="360" height="140" rx="28" fill="#245b82" stroke="#16324f" stroke-width="3"/>')
        parts.append(f'<text class="root" x="{cx}" y="{cy+10}" text-anchor="middle" direction="rtl">{html.escape(root_label)}</text>')
        palette = ["#dceeff", "#e1f4e8", "#fff0d8", "#f0e7ff", "#fde4e4"]
        for index, (node, pos) in enumerate(zip(nodes, positions)):
            px, py = pos
            label = html.escape(str(node.get("label", ""))[:88])
            x, y = px - 150, py - 54
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="300" height="108" rx="20" fill="{palette[index % len(palette)]}" stroke="#7894af" stroke-width="2"/>')
            # Keep the text on one line but allow natural SVG direction for Arabic.
            parts.append(f'<text class="node" x="{px:.1f}" y="{py+8:.1f}" text-anchor="middle" direction="rtl">{label}</text>')
        parts.append(f'<text x="{width-28}" y="{height-22}" text-anchor="end" font-size="15" fill="#687d91">LOKY Study Tools</text>')
        parts.append('</svg>')
        target = self.output_dir / f"mind_map_{_safe_name(title)}_{datetime.now():%Y%m%d_%H%M%S}.svg"
        target.write_text("\n".join(parts), encoding="utf-8")
        return target

    def create_study_slides(self, title: str, guide: dict[str, Any]) -> Path:
        """Build an editable PowerPoint study deck from a structured study guide."""
        try:
            from pptx import Presentation
            from pptx.util import Inches, Pt
            from pptx.dml.color import RGBColor
        except ImportError as exc:
            raise MediaStudyError("إنشاء عرض الشرائح يحتاج python-pptx. ثبّته من requirements.txt.") from exc
        from pptx.enum.text import PP_ALIGN

        def rtl(paragraph, text):
            """Arabic text reads right-to-left: set paragraph direction and right alignment."""
            if re.search(r"[\u0600-\u06FF]", str(text)):
                paragraph.alignment = PP_ALIGN.RIGHT
                paragraph._p.get_or_add_pPr().set("rtl", "1")

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        blank = prs.slide_layouts[6]

        def add_text_slide(heading: str, body: str, subtitle: str = ""):
            slide = prs.slides.add_slide(blank)
            bg = slide.background.fill
            bg.solid(); bg.fore_color.rgb = RGBColor(246, 249, 252)
            title_box = slide.shapes.add_textbox(Inches(.65), Inches(.35), Inches(12), Inches(.8))
            title_tf = title_box.text_frame; title_tf.clear()
            para = title_tf.paragraphs[0]; para.text = heading; para.font.size = Pt(28); rtl(para, heading)
            para.font.bold = True; para.font.color.rgb = RGBColor(29, 74, 112)
            if subtitle:
                sub = slide.shapes.add_textbox(Inches(.7), Inches(1.15), Inches(12), Inches(.45))
                sp = sub.text_frame.paragraphs[0]; sp.text = subtitle; sp.font.size = Pt(14); rtl(sp, subtitle)
                sp.font.color.rgb = RGBColor(95, 112, 129)
            box = slide.shapes.add_textbox(Inches(.85), Inches(1.85), Inches(11.65), Inches(5.1))
            tf = box.text_frame; tf.word_wrap = True; tf.clear()
            for index, line in enumerate([x for x in str(body or "").splitlines() if x.strip()] or ["راجع الفكرة ثم اختبر نفسك."]):
                p = tf.paragraphs[0] if index == 0 else tf.add_paragraph()
                p.text = line[:500]
                rtl(p, line)
                p.level = 0
                p.font.size = Pt(19 if len(line) < 150 else 16)
                p.font.color.rgb = RGBColor(39, 52, 66)
                p.space_after = Pt(12)
            return slide

        add_text_slide(str(title)[:100], str(guide.get("overview", "")), "عرض مذاكرة أُنشئ بواسطة LOKY")
        for section in guide.get("sections", [])[:10]:
            if isinstance(section, dict):
                add_text_slide(str(section.get("heading", "شرح"))[:100], str(section.get("body", "")))
        terms = guide.get("key_terms", [])
        if terms:
            body = "\n".join(f"• {x.get('term','')}: {x.get('definition','')}" for x in terms if isinstance(x, dict))
            add_text_slide("المصطلحات الأساسية", body)
        for heading, key in (("القوانين والمعادلات", "formulas"), ("نصائح الامتحان", "exam_tips"), ("اختبر نفسك", "self_check")):
            values = guide.get(key, [])
            if values:
                add_text_slide(heading, "\n".join("• " + str(x) for x in values))
        target = self.output_dir / f"study_slides_{_safe_name(title)}_{datetime.now():%Y%m%d_%H%M%S}.pptx"
        prs.save(target)
        return target

    def create_audio_overview(self, title: str, script: str, voice: str = "Yasmin") -> Path:
        """Create a local Egyptian-Arabic overview using VoiceTuT when provisioned."""
        text = str(script or "").strip()
        if len(text) < 40:
            raise MediaStudyError("نص الملخص الصوتي قصير جدًا.")
        if len(text) > 12000:
            text = text[:12000]
        stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
        target = self.output_dir / f"audio_overview_{_safe_name(title)}_{stamp}.wav"
        local_error = ""
        try:
            from loky_speech import synthesize_voicetut
            from luna_voice_profiles import speaker_id_from_name
            speaker = speaker_id_from_name(voice) or "Yasmin"
            synthesize_voicetut(text, str(target), speaker=speaker, rate="+0%")
            if target.is_file() and target.stat().st_size >= 1000:
                return target
            local_error = "VoiceTuT لم ينتج ملف WAV صالحًا"
        except Exception as exc:
            local_error = f"{type(exc).__name__}: {str(exc)[:160]}"
            target.unlink(missing_ok=True)
        # A local Windows speech engine is an explicit fallback, not a network voice.
        wav = self._offline_speech(text, target)
        if wav is not None:
            return wav
        raise MediaStudyError(
            f"تعذر إنشاء الملخص الصوتي المحلي ({local_error}). "
            "أضف checkpoint VoiceTuT محليًا أو فعّل صوت Windows المتاح."
        )

    @staticmethod
    def _offline_speech(text: str, target: Path) -> Path | None:
        """Best-effort local TTS to a WAV file. Returns None when no engine produced audio."""
        try:
            if os.name == "nt":
                script_file = target.with_suffix(".txt")
                script_file.write_text(text[:8000], encoding="utf-8")
                ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      "$v=$s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'ar*' } | Select-Object -First 1; "
                      "if($v){$s.SelectVoice($v.VoiceInfo.Name)}; "
                      f"$s.SetOutputToWaveFile('{target}'); $s.Speak([IO.File]::ReadAllText('{script_file}', [Text.Encoding]::UTF8)); $s.Dispose()")
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=300, check=False)
                script_file.unlink(missing_ok=True)
                if target.is_file() and target.stat().st_size >= 1000:
                    return target
        except Exception:
            target.unlink(missing_ok=True)
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.save_to_file(text[:8000], str(target))
            engine.runAndWait()
            if target.is_file() and target.stat().st_size >= 1000:
                return target
        except Exception:
            target.unlink(missing_ok=True)
        return None
