"""National ID Shield core engine.

Finds Egyptian national ID numbers (الرقم القومي) inside PDFs and images,
using a local AI OCR engine (RapidOCR / PP-OCRv5 Arabic, ONNX) plus strict
structural validation of the 14-digit number, then isolates matching files
into separate folders.

Everything runs locally. No file and no ID number ever leaves the machine.
Reports only ever contain masked numbers.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Optional

APP_NAME = "National ID Shield Lite"
APP_NAME_AR = "عازل الأرقام القومية — الخفيفة"
VERSION = "1.4.1-lite"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".gif"}
PDF_EXTS = {".pdf"}
SUPPORTED_EXTS = IMAGE_EXTS | PDF_EXTS

# Governorate codes used in digits 8-9 of the Egyptian national ID.
GOVERNORATES = {
    "01": "القاهرة", "02": "الإسكندرية", "03": "بورسعيد", "04": "السويس",
    "11": "دمياط", "12": "الدقهلية", "13": "الشرقية", "14": "القليوبية",
    "15": "كفر الشيخ", "16": "الغربية", "17": "المنوفية", "18": "البحيرة",
    "19": "الإسماعيلية", "21": "الجيزة", "22": "بني سويف", "23": "الفيوم",
    "24": "المنيا", "25": "أسيوط", "26": "سوهاج", "27": "قنا", "28": "أسوان",
    "29": "الأقصر", "31": "البحر الأحمر", "32": "الوادي الجديد",
    "33": "مطروح", "34": "شمال سيناء", "35": "جنوب سيناء",
    "88": "خارج الجمهورية",
}

KEYWORDS = (
    "الرقم القومي", "رقم قومي", "رقمه القومي", "رقمها القومي",
    "بطاقة الرقم", "بطاقه الرقم", "national id", "nationalid",
    "national number", "الرقمالقومي",
)

_DIGIT_MAP = {}
for i in range(10):
    _DIGIT_MAP[chr(0x0660 + i)] = str(i)  # Arabic-Indic ٠١٢٣٤٥٦٧٨٩
    _DIGIT_MAP[chr(0x06F0 + i)] = str(i)  # Eastern Arabic ۰۱۲۳۴۵۶۷۸۹

# Characters OCR commonly confuses with digits, fixed only inside
# digit-heavy tokens so normal words are never mangled.
_OCR_FIX = {"O": "0", "o": "0", "Q": "0", "l": "1", "I": "1", "|": "1",
            "S": "5", "B": "8", "Z": "2"}


def normalize_digits(text: str) -> str:
    return "".join(_DIGIT_MAP.get(ch, ch) for ch in text or "")


def mask_id(digits: str) -> str:
    if len(digits) < 6:
        return "***"
    return f"{digits[:3]}********{digits[-2:]}"


def checksum_ok(digits: str) -> bool:
    """Community reverse-engineered check digit (unofficial).

    Used only as a confidence bonus, never as a hard rejection.
    """
    if len(digits) != 14 or not digits.isdigit():
        return False
    weights = [2, 7, 6, 5, 4, 3, 2, 7, 6, 5, 4, 3, 2]
    total = sum(int(d) * w for d, w in zip(digits[:13], weights))
    check = 11 - (total % 11)
    if check in (10, 11):
        check = 0
    return check == int(digits[13])


@dataclass
class IdVerdict:
    digits: str
    status: str            # "confirmed" | "probable"
    score: int             # 0..100
    reasons: list = field(default_factory=list)
    page: int = 0          # 1-based PDF page where found (0 = image/text)

    @property
    def masked(self) -> str:
        return mask_id(self.digits)


def validate_id(digits: str) -> Optional[IdVerdict]:
    """Structural validation of a 14-digit candidate.

    Returns a verdict for confirmed/probable IDs, or None when the
    candidate cannot plausibly be an Egyptian national ID.
    """
    if len(digits) != 14 or not digits.isdigit():
        return None
    if digits[0] not in "23":
        return None
    if len(set(digits)) == 1:
        return None
    century = 1900 if digits[0] == "2" else 2000
    yy, mm, dd = int(digits[1:3]), int(digits[3:5]), int(digits[5:7])
    gov = digits[7:9]
    reasons, score = [], 0
    try:
        born = date(century + yy, mm, dd)
        if born > date.today():
            return None
        if (date.today() - born).days > 115 * 365:
            return None
        score += 45
        reasons.append(f"تاريخ ميلاد صحيح {born.isoformat()}")
    except ValueError:
        # One OCR digit error in the date is plausible; keep as probable
        # only when month/day are close to sane.
        if not (1 <= mm <= 19 and 1 <= dd <= 39):
            return None
        score += 15
        reasons.append("تاريخ ميلاد قريب من الصحيح (احتمال خطأ قراءة)")
    if gov in GOVERNORATES:
        score += 30
        reasons.append(f"كود محافظة صحيح ({GOVERNORATES[gov]})")
    else:
        score += 5
        reasons.append(f"كود محافظة غير معروف ({gov})")
    if digits[9:13] != "0000":
        score += 10
    if checksum_ok(digits):
        score += 15
        reasons.append("رقم التحقق مطابق")
    status = "confirmed" if score >= 85 else "probable" if score >= 55 else None
    if status is None:
        return None
    return IdVerdict(digits=digits, status=status, score=min(score, 100),
                     reasons=reasons)


_TOKEN_RE = re.compile(r"[0-9٠-٩۰-۹OoQlI|SBZ][0-9٠-٩۰-۹OoQlI|SBZ \t\-./]{11,}[0-9٠-٩۰-۹OoQlI|SBZ]")


def _clean_token(token: str) -> str:
    token = normalize_digits(token)
    out = []
    for ch in token:
        if ch.isdigit():
            out.append(ch)
        elif ch in _OCR_FIX:
            out.append(_OCR_FIX[ch])
    return "".join(out)


def find_ids_in_text(text: str) -> list[IdVerdict]:
    """Find national ID candidates in a block of text (best first)."""
    if not text:
        return []
    text = normalize_digits(text)
    lowered = text.lower()
    has_keyword = any(k in lowered for k in KEYWORDS)
    found: dict[str, IdVerdict] = {}

    def consider(digits: str, bonus: int, why: str):
        verdict = validate_id(digits)
        if verdict is None:
            return
        verdict.score = min(100, verdict.score + bonus)
        if verdict.score >= 85:
            verdict.status = "confirmed"
        if why:
            verdict.reasons.append(why)
        old = found.get(digits)
        if old is None or verdict.score > old.score:
            found[digits] = verdict

    for match in _TOKEN_RE.finditer(text):
        digits = _clean_token(match.group(0))
        if len(digits) < 13:
            continue
        bonus = 8 if has_keyword else 0
        why = "بجوار كلمة الرقم القومي" if has_keyword else ""
        if len(digits) == 14:
            if validate_id(digits) is not None:
                consider(digits, bonus, why)
            else:
                # Only fall back to the reversed reading when the
                # as-read number cannot be an ID; adding both would put
                # a wrong reversed number in the extracted .txt.
                consider(digits[::-1], bonus - 6, "مقروء بالعكس (اتجاه عربي)")
        elif len(digits) > 14 and len(digits) % 14 == 0 and any(
                validate_id(digits[i:i + 14]) is not None
                for i in range(0, len(digits), 14)):
            # Several complete IDs glued by spaces (a table row/column):
            # take the exact 14-digit chunks, not shifted windows.
            for i in range(0, len(digits), 14):
                consider(digits[i:i + 14], bonus, why)
        elif len(digits) > 14:
            # Longer digit strings are usually two student codes / numbers
            # glued together by OCR or table layout. A 14-digit window inside
            # them is only trusted as confirmed when the check digit matches
            # AND an ID keyword is nearby; otherwise it stays "probable".
            for i in range(len(digits) - 13):
                window = digits[i:i + 14]
                v = validate_id(window)
                if v is None:
                    continue
                if checksum_ok(window) and has_keyword:
                    consider(window, bonus, why)
                else:
                    v.status = "probable"
                    v.score = min(v.score, 75)
                    v.reasons.append("جزء من سلسلة أرقام أطول (احتمال أكواد ملزقة)")
                    old_v = found.get(window)
                    if old_v is None or v.score > old_v.score:
                        found[window] = v
        else:  # 13 digits: one digit probably dropped by OCR
            if digits[0] in "23":
                probe = digits + "0"
                v = validate_id(probe)
                if v is not None and v.score >= 70:
                    v.digits = digits
                    v.status = "probable"
                    v.score = min(v.score, 80)
                    v.reasons.append("١٣ رقم فقط (رقم سقط في القراءة غالباً)")
                    if digits not in found:
                        found[digits] = v
    return sorted(found.values(), key=lambda v: -v.score)


# ---------------------------------------------------------------- OCR engine
# Lite build: direct ONNX pipeline (see lite_ocr.py), no OpenCV/RapidOCR/Qt.
from lite_ocr import LiteOcrEngine as OcrEngine  # noqa: E402


# ------------------------------------------------------------------- scanning

@dataclass
class FileResult:
    path: Path
    status: str = "clean"      # confirmed | probable | clean | error
    verdicts: list = field(default_factory=list)
    pages_checked: int = 0
    method: str = ""
    error: str = ""
    destination: Optional[Path] = None
    incomplete: bool = False   # stopped mid-file: verdict is not final

    @property
    def best(self) -> Optional[IdVerdict]:
        return self.verdicts[0] if self.verdicts else None


def _merge(result: FileResult, verdicts: Iterable[IdVerdict], page: int = 0):
    by_digits = {v.digits: v for v in result.verdicts}
    for v in verdicts:
        if page and not v.page:
            v.page = page
        old = by_digits.get(v.digits)
        if old is None or v.score > old.score:
            by_digits[v.digits] = v
    result.verdicts = sorted(by_digits.values(), key=lambda v: -v.score)
    if result.verdicts:
        result.status = result.verdicts[0].status


def _ocr_and_merge(ocr, img, result: FileResult, page: int = 0,
                   exhaustive: bool = False) -> str:
    """OCR one orientation; if it looks like a digit table (especially
    Arabic-Indic digits ٠١٢٣, which the recogniser often drops a digit
    from), retry upscaled and inverted and merge everything found.
    Extracted numbers are normalised to Western digits by find_ids_in_text."""
    text = ocr.read_image(img)
    _merge(result, find_ids_in_text(text), page=page)
    digit_heavy = (any("\u0660" <= ch <= "\u0669" for ch in text)
                   or any(len(tok) >= 10 for tok in text.split()))
    if digit_heavy and (exhaustive or result.status != "confirmed"):
        from PIL import Image, ImageOps
        try:
            big = img.resize((min(img.width * 2, 3400),
                              min(img.height * 2, 3400)), Image.LANCZOS)
            _merge(result, find_ids_in_text(ocr.read_image(big)), page=page)
        except Exception:
            pass
        if exhaustive or result.status != "confirmed":
            try:
                _merge(result, find_ids_in_text(
                    ocr.read_image(ImageOps.invert(img.convert("RGB")))),
                    page=page)
            except Exception:
                pass
    return text


def scan_image(path: Path, ocr: OcrEngine, deep: bool = False,
               exhaustive: bool = False) -> FileResult:
    from PIL import Image, ImageOps
    result = FileResult(path=path, method="OCR")
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        # Very large photos are downscaled; tiny ones upscaled for OCR.
        w, h = img.size
        longest = max(w, h)
        if longest > 2600:
            scale = 2600 / longest
            img = img.resize((int(w * scale), int(h * scale)))
        elif longest < 900:
            scale = 1400 / max(longest, 1)
            img = img.resize((int(w * scale), int(h * scale)))
        text = _ocr_and_merge(ocr, img, result, exhaustive=exhaustive)
        result.pages_checked = 1
        # Extra rotation passes when nothing confirmed was found and the
        # first pass looked weak (few lines) or deep mode is on.
        lines = [ln for ln in text.splitlines() if ln.strip()]
        weak = len(lines) < 3
        looks_upright = (len(lines) >= 4 and len(text) >= 80
                         and not any(len(tok) >= 10 for tok in text.split()))
        if result.status != "confirmed" and (deep or not looks_upright):
            _ocr_and_merge(ocr, img.rotate(180, expand=True), result,
                           exhaustive=exhaustive)
        if result.status != "confirmed" and (deep or not looks_upright):
            for angle in (90, 270):
                rotated = img.rotate(angle, expand=True)
                _ocr_and_merge(ocr, rotated, result, exhaustive=exhaustive)
                if result.status == "confirmed":
                    break
    return result


def scan_pdf(path: Path, ocr: OcrEngine, deep: bool = False,
             should_stop: Optional[Callable[[], bool]] = None,
             log: Optional[Callable[[str], None]] = None,
             only_pages: Optional[set] = None,
             exhaustive: bool = False) -> FileResult:
    """Lite PDF scan: pypdf for the text layer, PDFium to render pages."""
    result = FileResult(path=path, method="نص + OCR")
    # 1) text layer (fast, exact)
    page_texts: list[str] = []
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                result.status = "error"
                result.error = "الملف محمي بكلمة مرور"
                return result
        for page in reader.pages:
            page_texts.append(page.extract_text() or "")
    except Exception:
        page_texts = []
    for i, text in enumerate(page_texts, 1):
        if only_pages and i not in only_pages:
            continue
        _merge(result, find_ids_in_text(text), page=i)
    if result.status == "confirmed" and not deep:
        result.pages_checked = len(page_texts)
        return result
    # 2) render pages and OCR (camera-scanned PDFs)
    import pypdfium2 as pdfium
    from PIL import Image
    pdf = pdfium.PdfDocument(path.read_bytes())  # bytes: PDFium mishandles Arabic filenames on Windows
    total_pages = len(pdf)
    # Large scanned files: OCR a sample of pages instead of the whole book
    # (the text layer above still covers every page). First pages, last
    # pages and an even spread in between.
    sample_pages = None
    if not deep and not only_pages and total_pages > 40:
        picks = set(range(1, 11)) | set(range(total_pages - 4, total_pages + 1))
        step = max(1, total_pages // 15)
        picks |= set(range(1, total_pages + 1, step))
        sample_pages = picks
        if log:
            log(f"   📖 ملف كبير ({total_pages} صفحة): هفحص عينة "
                f"{len(sample_pages)} صفحة بالـOCR بدل الملف كله")
    elif log and total_pages > 30:
        log(f"   📖 ملف كبير: {total_pages} صفحة، هياخد وقت شوية…")
    try:
        for i in range(total_pages):
            if only_pages and (i + 1) not in only_pages:
                continue
            if sample_pages and (i + 1) not in sample_pages:
                continue
            if log and total_pages > 30 and i and i % 10 == 0:
                log(f"   … وصلت صفحة {i} من {total_pages}")
            if should_stop and should_stop():
                # Stopped before every page was checked. Unless an ID is
                # already confirmed, this verdict must not be recorded as
                # final (a "clean" here could hide an ID on a later page).
                if result.status != "confirmed":
                    result.incomplete = True
                break
            result.pages_checked += 1
            text = page_texts[i] if i < len(page_texts) else ""
            if not deep and len(text.strip()) >= 60:
                # Rich text layer: trust it, skip OCR entirely (huge speedup
                # on table/list PDFs and avoids OCR gluing student codes).
                continue
            page = pdf[i]
            bitmap = page.render(scale=170 / 72)
            img = bitmap.to_pil().convert("RGB")
            ocr_text = _ocr_and_merge(ocr, img, result, page=i + 1,
                                      exhaustive=exhaustive)
            lines = [ln for ln in ocr_text.splitlines() if ln.strip()]
            looks_upright = (len(lines) >= 4 and len(ocr_text) >= 80
                             and not any(len(t) >= 10 for t in ocr_text.split()))
            if result.status != "confirmed" and (deep or not looks_upright):
                _ocr_and_merge(ocr, img.rotate(180, expand=True), result,
                               page=i + 1, exhaustive=exhaustive)
            if result.status != "confirmed" and (deep or not looks_upright):
                for angle in (90, 270):
                    _ocr_and_merge(ocr, img.rotate(angle, expand=True),
                                   result, page=i + 1, exhaustive=exhaustive)
                    if result.status == "confirmed":
                        break
            if result.status == "confirmed" and not deep and not exhaustive:
                break
    finally:
        pdf.close()
    return result


def scan_file(path: Path, ocr: OcrEngine, deep: bool = False,
              should_stop: Optional[Callable[[], bool]] = None,
              log: Optional[Callable[[str], None]] = None,
              only_pages: Optional[set] = None,
             exhaustive: bool = False) -> FileResult:
    try:
        if path.suffix.lower() in PDF_EXTS:
            return scan_pdf(path, ocr, deep=deep, should_stop=should_stop,
                            log=log, only_pages=only_pages,
                            exhaustive=exhaustive)
        return scan_image(path, ocr, deep=deep, exhaustive=exhaustive)
    except Exception as exc:  # corrupt file, unsupported image, ...
        return FileResult(path=path, status="error", error=str(exc)[:300])


# ------------------------------------------------------------------ organiser

FOLDER_CONFIRMED = "01_فيه_رقم_قومي_مؤكد"
FOLDER_PROBABLE = "02_محتاج_مراجعة"
FOLDER_CLEAN = "03_نظيف"
FOLDER_ERROR = "04_أخطاء"


@dataclass
class ScanConfig:
    input_dir: Path
    output_dir: Path
    mode: str = "move"          # move | copy | report_only
    move_clean: bool = False
    deep: bool = False
    recursive: bool = True
    file_types: str = "all"     # all | images | pdf
    extract_txt: bool = False   # EXPERIMENTAL: write extracted IDs to .txt
    quiet: bool = False         # limit OCR threads (fans stay quiet)
    auto_deep_review: bool = False  # deep-recheck probable files before placing


class Organiser:
    """Scans a folder, isolates files with national IDs, keeps a report,
    a resume state and an undo manifest."""

    def __init__(self, config: ScanConfig,
                 log: Optional[Callable[[str], None]] = None,
                 progress: Optional[Callable[[int, int, FileResult], None]] = None):
        self.cfg = config
        self.log = log or (lambda _m: None)
        self.progress = progress or (lambda _d, _t, _r: None)
        self.ocr = OcrEngine(log=self.log, quiet=config.quiet)
        self.stop_requested = False
        self.counts = {"confirmed": 0, "probable": 0, "clean": 0,
                       "error": 0, "skipped": 0}
        self._hash_cache: dict = {}  # sha256 -> (status, verdicts, pages, error)

    # -- state ---------------------------------------------------------
    @property
    def state_path(self) -> Path:
        return self.cfg.output_dir / "state.db"

    def _db(self) -> sqlite3.Connection:
        self.cfg.output_dir.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.state_path)
        db.execute("""CREATE TABLE IF NOT EXISTS processed(
            path TEXT, size INTEGER, mtime REAL, status TEXT,
            deep INTEGER DEFAULT 0, version TEXT DEFAULT '',
            PRIMARY KEY(path, size, mtime))""")
        cols = {row[1] for row in db.execute("PRAGMA table_info(processed)")}
        if "deep" not in cols:  # state.db from an older version
            db.execute("ALTER TABLE processed ADD COLUMN deep INTEGER DEFAULT 0")
        if "version" not in cols:
            db.execute("ALTER TABLE processed ADD COLUMN version TEXT DEFAULT ''")
        return db

    # -- discovery -----------------------------------------------------
    def discover(self) -> list[Path]:
        root = self.cfg.input_dir
        out = self.cfg.output_dir.resolve()
        files = []
        walker = root.rglob("*") if self.cfg.recursive else root.glob("*")
        for p in walker:
            if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTS:
                continue
            if self.cfg.file_types == "images" and p.suffix.lower() not in IMAGE_EXTS:
                continue
            if self.cfg.file_types == "pdf" and p.suffix.lower() not in PDF_EXTS:
                continue
            try:
                if out in p.resolve().parents:
                    continue  # never rescan our own output
            except OSError:
                continue
            files.append(p)
        return sorted(files)

    # -- moving --------------------------------------------------------
    def _destination(self, src: Path, status: str) -> Path:
        folder = {"confirmed": FOLDER_CONFIRMED,
                  "probable": FOLDER_PROBABLE,
                  "clean": FOLDER_CLEAN,
                  "error": FOLDER_ERROR}[status]
        try:
            rel = src.resolve().relative_to(self.cfg.input_dir.resolve())
        except ValueError:
            rel = Path(src.name)
        dest = self.cfg.output_dir / folder / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.resolve() != src.resolve():
            stem, suffix = dest.stem, dest.suffix
            n = 2
            while dest.exists():
                dest = dest.with_name(f"{stem} ({n}){suffix}")
                n += 1
        return dest

    def _place(self, result: FileResult, manifest: list):
        status = result.status
        if self.cfg.mode == "report_only":
            self._extract_txt(result, None)
            return
        if status == "clean" and not self.cfg.move_clean:
            return
        dest = self._destination(result.path, status)
        if dest.resolve() == result.path.resolve():
            result.destination = dest
            return
        if self.cfg.mode == "move":
            shutil.move(str(result.path), str(dest))
        else:
            shutil.copy2(str(result.path), str(dest))
        result.destination = dest
        manifest.append({"from": str(result.path), "to": str(dest),
                         "mode": self.cfg.mode, "status": status})
        self._extract_txt(result, dest)

    def _extract_txt(self, result: FileResult, dest: Optional[Path]):
        """EXPERIMENTAL (قسم التجربة): write found ID numbers to a .txt
        named after the source file, next to the classified copy.
        Contains FULL numbers — the user explicitly opted in."""
        if not self.cfg.extract_txt or not result.verdicts:
            return
        if dest is not None:
            txt_path = dest.with_suffix(".txt")
        else:
            folder = self.cfg.output_dir / "أرقام_مستخرجة_تجريبي"
            folder.mkdir(parents=True, exist_ok=True)
            txt_path = folder / (result.path.stem + ".txt")
        # One national ID per line, nothing else (user request).
        # Only complete 14-digit numbers are saved; partial reads are skipped.
        lines = []
        for v in result.verdicts:
            if len(v.digits) == 14 and v.digits not in lines:
                lines.append(v.digits)
        if not lines:
            return
        txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.log(f"🧪 تجريبي: اتكتب {txt_path.name} فيه "
                 f"{len(lines)} رقم — خلي بالك، فيه الأرقام كاملة.")

    def _write_summary(self, elapsed, total, slowest, error_files):
        lines = [
            "ملخص الفحص — عازل الأرقام القومية (الخفيفة)",
            f"التاريخ: {time.strftime('%Y-%m-%d %H:%M')}",
            f"فولدر الملفات: {self.cfg.input_dir}",
            f"إجمالي الملفات: {total}",
            f"المدة: {elapsed/60:.1f} دقيقة",
            "",
            f"🔴 فيه رقم قومي مؤكد: {self.counts['confirmed']}",
            f"🟡 محتاج مراجعة: {self.counts['probable']}",
            f"🟢 نظيف: {self.counts['clean']}",
            f"⚠️ أخطاء (اتنقلت لفولدر {FOLDER_ERROR}): {self.counts['error']}",
            f"⏭️ تم تخطيه (مفحوص قبل كده): {self.counts['skipped']}",
        ]
        if slowest:
            lines += ["", "أبطأ ملفات:"]
            for secs, name in sorted(slowest, reverse=True)[:5]:
                lines.append(f"- {name}: {secs:.0f} ثانية")
        if error_files:
            lines += ["", "ملفات فيها أخطاء:"]
            for name, err in error_files:
                lines.append(f"- {name}: {err}")
        try:
            self.cfg.output_dir.mkdir(parents=True, exist_ok=True)
            (self.cfg.output_dir / "ملخص_الفحص.txt").write_text(
                "\n".join(lines) + "\n", encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def _file_hash(path: Path) -> str:
        """SHA-256 of file content, for duplicate detection. '' on error."""
        try:
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 256), b""):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return ""

    # -- main run ------------------------------------------------------
    def run(self) -> dict:
        files = self.discover()
        total = len(files)
        self.log(f"تم العثور على {total} ملف PDF/صورة للفحص.")
        db = self._db()
        manifest: list = []
        report_path = self.cfg.output_dir / "report.csv"
        new_report = not report_path.exists()
        report = open(report_path, "a", newline="", encoding="utf-8-sig")
        writer = csv.writer(report)
        if new_report:
            writer.writerow(["الملف", "الحالة", "الرقم (مخفي)", "الثقة",
                             "الأسباب", "صفحات مفحوصة", "الوجهة", "خطأ"])
        started = time.time()
        slowest: list = []
        error_files: list = []
        try:
            for idx, path in enumerate(files, 1):
                if self.stop_requested:
                    self.log("تم الإيقاف بناءً على طلبك. يمكنك الاستكمال لاحقاً.")
                    break
                stat = path.stat()
                seen = db.execute(
                    "SELECT status, deep, version FROM processed "
                    "WHERE path=? AND size=? AND mtime=?",
                    (str(path), stat.st_size, stat.st_mtime)).fetchone()
                seen_deep = bool(seen and seen[1])
                seen_version = seen[2] if seen else ""
                # A normal scan never redoes finished files. A DEEP scan
                # redoes files only ever scanned normally (or by sampling),
                # otherwise "deep-check the clean ones" would skip them all.
                # With extraction on, a file scanned by an older version
                # is rescanned once, otherwise testing an extraction fix
                # on the same folder would silently skip everything.
                stale_extract = (self.cfg.extract_txt
                                 and seen_version != VERSION)
                if (seen and self.cfg.mode != "report_only"
                        and not stale_extract
                        and (not self.cfg.deep or seen_deep)):
                    self.counts["skipped"] += 1
                    continue
                file_started = time.time()
                interrupted = False
                try:
                    digest = self._file_hash(path)
                    cached = self._hash_cache.get(digest) if digest else None
                    if cached is not None:
                        # Same content already scanned this run (duplicate
                        # under another name): reuse the verdict, skip OCR.
                        status, verdicts, pages, error = cached
                        result = FileResult(path=path, status=status,
                                            verdicts=list(verdicts),
                                            pages_checked=pages, error=error,
                                            method="مكرر")
                        self.log(f"♻️ ملف مكرر، خد نتيجة النسخة الأولى "
                                 f"من غير فحص: {path.name}")
                    else:
                        self.log(f"[{idx}/{total}] جاري فحص: {path.name}")
                        result = scan_file(path, self.ocr, deep=self.cfg.deep, log=self.log,
                                           should_stop=lambda: self.stop_requested,
                                           exhaustive=self.cfg.extract_txt)
                        if (result.status == "probable"
                                and self.cfg.auto_deep_review
                                and not self.cfg.deep
                                and not self.stop_requested):
                            # Deep-recheck only the doubtful file, before it
                            # reaches the user's review folder.
                            pages = {v.page for v in result.verdicts if v.page}
                            self.log(f"🔎 إعادة فحص عميق للصفحات المشكوك فيها "
                                     f"{sorted(pages) or ''} من: {path.name}")
                            deep_result = scan_file(
                                path, self.ocr, deep=True,
                                should_stop=lambda: self.stop_requested,
                                only_pages=pages or None)
                            if deep_result.status != "error":
                                _merge(result, deep_result.verdicts)
                                result.pages_checked = max(
                                    result.pages_checked,
                                    deep_result.pages_checked)
                                if (deep_result.incomplete
                                        and result.status != "confirmed"):
                                    result.incomplete = True
                        if digest and not result.incomplete:
                            self._hash_cache[digest] = (
                                result.status, list(result.verdicts),
                                result.pages_checked, result.error)
                    if result.incomplete:
                        # Stopped mid-file: do not move it, do not record it
                        # as clean/probable, do not mark it processed. The
                        # next run rescans it from the start.
                        interrupted = True
                        self.log(f"⏸️ وقفت أثناء فحص {path.name}، فمش "
                                 f"هسجّله كنتيجة نهائية — هيتفحص من الأول "
                                 f"المرة الجاية.")
                    else:
                        self._place(result, manifest)
                except Exception as exc:  # one bad file never kills the scan
                    result = FileResult(path=path, status="error",
                                        error=f"{type(exc).__name__}: {exc}")
                    self.log(f"⚠️ تخطيت ملف بسبب خطأ: {path.name} ({exc})")
                    try:
                        self._place(result, manifest)
                    except Exception:
                        pass  # still recorded in report/summary below
                if interrupted:
                    break  # nothing recorded for the half-scanned file
                self.counts[result.status] = self.counts.get(result.status, 0) + 1
                slowest.append((time.time() - file_started, path.name))
                if result.status == "error":
                    error_files.append((path.name, result.error))
                best = result.best
                writer.writerow([
                    str(path),
                    {"confirmed": "فيه رقم قومي مؤكد",
                     "probable": "محتاج مراجعة",
                     "clean": "نظيف", "error": "خطأ"}[result.status],
                    best.masked if best else "",
                    best.score if best else "",
                    "؛ ".join(best.reasons) if best else "",
                    result.pages_checked,
                    str(result.destination or ""),
                    result.error,
                ])
                report.flush()
                db.execute(
                    "INSERT OR REPLACE INTO processed VALUES (?,?,?,?,?,?)",
                    (str(path), stat.st_size, stat.st_mtime, result.status,
                     1 if (self.cfg.deep or seen_deep) else 0, VERSION))
                db.commit()
                label = {"confirmed": "🔴 رقم قومي مؤكد",
                         "probable": "🟡 محتاج مراجعة",
                         "clean": "🟢 نظيف", "error": "⚠️ خطأ"}[result.status]
                extra = f" {best.masked} (ثقة {best.score}٪)" if best else ""
                self.log(f"[{idx}/{total}] {label}: {path.name}{extra}")
                self.progress(idx, total, result)
        finally:
            report.close()
            db.close()
            if manifest:
                stamp = time.strftime("%Y%m%d-%H%M%S")
                undo_path = self.cfg.output_dir / f"undo-{stamp}.json"
                undo_path.write_text(json.dumps(
                    {"created": stamp, "moves": manifest},
                    ensure_ascii=False, indent=2), encoding="utf-8")
                (self.cfg.output_dir / "undo-latest.json").write_text(
                    json.dumps({"created": stamp, "moves": manifest},
                               ensure_ascii=False, indent=2), encoding="utf-8")
        elapsed = time.time() - started
        self._write_summary(elapsed, total, slowest, error_files)
        self.log(f"انتهى الفحص في {elapsed/60:.1f} دقيقة: "
                 f"مؤكد {self.counts['confirmed']}، مراجعة {self.counts['probable']}، "
                 f"نظيف {self.counts['clean']}، أخطاء {self.counts['error']}، "
                 f"تم تخطيه (مفحوص قبل كده) {self.counts['skipped']}.")
        return self.counts


def undo_last(output_dir: Path, log: Optional[Callable[[str], None]] = None) -> int:
    """Move files from the latest run back to their original places."""
    log = log or (lambda _m: None)
    manifest_path = output_dir / "undo-latest.json"
    if not manifest_path.exists():
        log("لا يوجد سجل تراجع.")
        return 0
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    restored = 0
    for move in reversed(data.get("moves", [])):
        src, dst = Path(move["to"]), Path(move["from"])
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if move.get("mode") == "copy":
            src.unlink(missing_ok=True)
        elif not dst.exists():
            shutil.move(str(src), str(dst))
        restored += 1
    manifest_path.unlink(missing_ok=True)
    log(f"تمت إعادة {restored} ملف لمكانه الأصلي.")
    return restored
