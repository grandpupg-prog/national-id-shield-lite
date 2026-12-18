"""Command line interface for National ID Shield Lite."""
from __future__ import annotations

import argparse
from pathlib import Path

from core_lite import Organiser, ScanConfig, undo_last


def main():
    parser = argparse.ArgumentParser(
        description="عزل ملفات PDF والصور اللي فيها أرقام قومية مصرية (نسخة خفيفة)")
    parser.add_argument("input", nargs="?", help="فولدر الملفات")
    parser.add_argument("-o", "--output", help="فولدر النتيجة")
    parser.add_argument("--mode", choices=["move", "copy", "report_only"],
                        default="move")
    parser.add_argument("--types", choices=["all", "images", "pdf"],
                        default="all", help="نوع الملفات: الكل / صور بس / PDF بس")
    parser.add_argument("--deep", action="store_true", help="فحص عميق")
    parser.add_argument("--move-clean", action="store_true")
    parser.add_argument("--quiet", action="store_true",
                        help="وضع هادي: حدّد استهلاك المعالج عشان المراوح")
    parser.add_argument("--extract-txt", action="store_true",
                        help="تجريبي: استخراج الأرقام في txt بنفس اسم الملف")
    parser.add_argument("--undo", action="store_true")
    args = parser.parse_args()
    if args.undo:
        if not args.output:
            parser.error("--undo محتاج --output")
        undo_last(Path(args.output), log=print)
        return
    if not args.input:
        parser.error("حدد فولدر الملفات")
    input_dir = Path(args.input)
    config = ScanConfig(
        input_dir=input_dir,
        output_dir=Path(args.output) if args.output
        else input_dir / "_تصنيف_الأرقام_القومية",
        mode=args.mode, deep=args.deep, move_clean=args.move_clean,
        file_types=args.types, extract_txt=args.extract_txt,
        quiet=args.quiet)
    Organiser(config, log=print).run()


if __name__ == "__main__":
    main()
