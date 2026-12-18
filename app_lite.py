"""National ID Shield Lite — Tkinter GUI (no Qt, keeps the EXE small)."""
from __future__ import annotations

import os
import queue
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core_lite import (APP_NAME_AR, FOLDER_CLEAN, FOLDER_CONFIRMED,
                       FOLDER_PROBABLE, VERSION, Organiser, ScanConfig,
                       undo_last)
import updater

BG = "#0f172a"
CARD = "#1e293b"
FG = "#e2e8f0"
MUTED = "#94a3b8"
ACCENT = "#0d9488"
DANGER = "#dc2626"
WARN_BG = "#3b2f0b"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME_AR} v{VERSION}")
        self.geometry("920x780")
        self.configure(bg=BG)
        self.events: queue.Queue = queue.Queue()
        self.organiser: Organiser | None = None
        self._update_offered = False
        self._build()
        self.after(120, self._poll)
        self.after(1500, self._check_update)
        self._log("جاهز. اختر فولدر الملفات ودوس ابدأ. النسخة الخفيفة: نفس التصنيف بحجم أصغر بكتير.")

    def _check_update(self):
        def work():
            info = updater.fetch_latest()
            if info and updater.is_newer(info.get("version", ""), VERSION):
                self.events.put(("update", info))
        threading.Thread(target=work, daemon=True).start()

    def _offer_update(self, info):
        if self._update_offered:
            return
        self._update_offered = True
        if messagebox.askyesno(
                APP_NAME_AR,
                f"فيه تحديث صغير جاهز (نسخة {info['version']}، حجمه حوالي "
                f"{info.get('size_kb', '?')} كيلوبايت بس، مش البرنامج كله).\n"
                "ننزّله ونعيد تشغيل البرنامج؟"):
            try:
                updater.download_and_install(info)
            except Exception as exc:
                messagebox.showerror(APP_NAME_AR, f"التحديث فشل: {exc}")
                return
            self._restart_after_update()

    @staticmethod
    def _restart_after_update():
        # Restart logic lives here, not in updater.py: the EXE launcher
        # imports the bundled updater before the update folder is on
        # sys.path, so an updated updater.py never actually loads.
        # app_lite.py does load from the update folder, so this runs.
        # Clear PyInstaller onefile markers so the new process extracts
        # its own temp folder instead of reusing (and losing) this one's.
        import subprocess
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("_MEIPASS", "_PYI"))}
        subprocess.Popen([sys.executable] + sys.argv[1:], env=env)
        os._exit(0)

    # ------------------------------------------------------------- helpers
    def _label(self, parent, text, size=11, color=FG, bold=False):
        return tk.Label(parent, text=text, bg=BG, fg=color,
                        font=("Segoe UI", size, "bold" if bold else "normal"),
                        justify="right", anchor="e")

    def _button(self, parent, text, command, bg=ACCENT):
        return tk.Button(parent, text=text, command=command, bg=bg, fg="white",
                         font=("Segoe UI", 11, "bold"), relief="flat",
                         padx=16, pady=8, cursor="hand2",
                         activebackground=bg, activeforeground="white")

    def _radio(self, parent, text, var, value):
        return tk.Radiobutton(parent, text=text, variable=var, value=value,
                              bg=BG, fg=FG, selectcolor=CARD,
                              font=("Segoe UI", 11), activebackground=BG,
                              activeforeground=FG)

    def _check(self, parent, text, var, bg=BG):
        return tk.Checkbutton(parent, text=text, variable=var, bg=bg, fg=FG,
                              selectcolor=CARD, font=("Segoe UI", 11),
                              activebackground=bg, activeforeground=FG,
                              justify="right")

    # ---------------------------------------------------------------- build
    def _build(self):
        pad = {"padx": 16, "pady": 6}
        self._label(self, f"🛡️ {APP_NAME_AR}", size=20, bold=True).pack(
            anchor="e", **pad)
        self._label(self,
                    "بيفحص PDF والصور بالذكاء الاصطناعي (حتى المصوّرة أو المقلوبة) "
                    "وبيعزل اللي فيها أرقام قومية. كل حاجة على جهازك.",
                    color=MUTED).pack(anchor="e", **pad)

        stats = tk.Frame(self, bg=BG)
        stats.pack(fill="x", **pad)
        self.cards = {}
        for key, label, color in (
            ("confirmed", "🔴 رقم قومي مؤكد", "#f87171"),
            ("probable", "🟡 محتاج مراجعة", "#fbbf24"),
            ("clean", "🟢 نظيف", "#34d399"),
            ("error", "⚠️ أخطاء", MUTED),
        ):
            frame = tk.Frame(stats, bg=CARD, padx=18, pady=10)
            frame.pack(side="right", expand=True, fill="x", padx=4)
            num = tk.Label(frame, text="0", bg=CARD, fg=color,
                           font=("Segoe UI", 22, "bold"))
            num.pack()
            tk.Label(frame, text=label, bg=CARD, fg=MUTED,
                     font=("Segoe UI", 10)).pack()
            self.cards[key] = num

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        for label, var, cmd in (
            ("📂 فولدر الملفات:", self.input_var, self._pick_input),
            ("📁 فولدر النتيجة:", self.output_var, self._pick_output),
        ):
            row = tk.Frame(self, bg=BG)
            row.pack(fill="x", **pad)
            self._button(row, "اختيار…", cmd, bg=CARD).pack(side="left")
            tk.Entry(row, textvariable=var, bg="#0b1220", fg="#f1f5f9",
                     insertbackground=FG, relief="flat",
                     font=("Segoe UI", 11)).pack(side="left", expand=True,
                                                  fill="x", padx=8, ipady=6)
            self._label(row, label, bold=True).pack(side="right")

        types = tk.Frame(self, bg=BG)
        types.pack(fill="x", **pad)
        self.types_var = tk.StringVar(value="all")
        self._label(types, "نوع الملفات:", bold=True).pack(side="right")
        for text, value in (("الكل (PDF + صور)", "all"),
                            ("صور بس 🖼️", "images"),
                            ("PDF بس", "pdf")):
            self._radio(types, text, self.types_var, value).pack(side="right", padx=6)

        modes = tk.Frame(self, bg=BG)
        modes.pack(fill="x", **pad)
        self.mode_var = tk.StringVar(value="move")
        for text, value in (("نقل الملفات (عزل فعلي)", "move"),
                            ("نسخ فقط", "copy"),
                            ("تقرير فقط", "report_only")):
            self._radio(modes, text, self.mode_var, value).pack(side="right", padx=6)

        checks = tk.Frame(self, bg=BG)
        checks.pack(fill="x", **pad)
        self.deep_var = tk.BooleanVar(value=False)
        self.clean_var = tk.BooleanVar(value=False)
        self.quiet_var = tk.BooleanVar(value=False)
        self._check(checks, "فحص عميق (أبطأ وأدق)", self.deep_var).pack(side="right", padx=6)
        self._check(checks, "انقل النظيف كمان لفولدر لوحده", self.clean_var).pack(side="right", padx=6)
        self._check(checks, "وضع هادي للمراوح 🌙", self.quiet_var).pack(side="right", padx=6)

        # ---- قسم التجربة (experimental) ----
        exp = tk.LabelFrame(self, text=" 🧪 قسم التجربة ", bg=WARN_BG, fg="#fbbf24",
                            font=("Segoe UI", 12, "bold"), padx=12, pady=8)
        exp.pack(fill="x", **pad)
        self.extract_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            exp, variable=self.extract_var, bg=WARN_BG, fg=FG, selectcolor=CARD,
            font=("Segoe UI", 11), activebackground=WARN_BG, activeforeground=FG,
            justify="right",
            text="استخراج الأرقام القومية في ملف txt بنفس اسم الصورة/PDF").pack(anchor="e")
        tk.Label(exp, bg=WARN_BG, fg="#fcd34d", font=("Segoe UI", 10),
                 justify="right",
                 text="⚠️ الملف النصي هيبقى فيه الأرقام كاملة جنب الملف المصنّف — "
                      "حافظ عليه زي ما بتحافظ على الأصل. دي إضافة تجريبية، "
                      "لو تمام قولّي «اعتمد» ونثبتها.").pack(anchor="e")

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill="x", **pad)
        self.start_btn = self._button(buttons, "▶ ابدأ الفحص والعزل", self._start)
        self.start_btn.pack(side="right", padx=4)
        self.stop_btn = self._button(buttons, "⏹ إيقاف", self._stop, bg=DANGER)
        self.stop_btn.pack(side="right", padx=4)
        self.stop_btn.configure(state="disabled")
        self._button(buttons, "فتح فولدر النتيجة", self._open_output,
                     bg=CARD).pack(side="right", padx=4)
        self._button(buttons, "↩ تراجع عن آخر نقل", self._undo,
                     bg=CARD).pack(side="right", padx=4)
        self._button(buttons, "🔍 مراجعة المشكوك فيه", self._review,
                     bg="#b45309").pack(side="right", padx=4)

        self.bar = ttk.Progressbar(self, mode="determinate")
        self.bar.pack(fill="x", **pad)
        self.log_view = tk.Text(self, bg="#0b1220", fg="#cbd5e1", relief="flat",
                                font=("Consolas", 10), wrap="word")
        self.log_view.pack(fill="both", expand=True, **pad)

    # ---------------------------------------------------------------- slots
    def _log(self, msg: str):
        self.log_view.insert("end", msg + "\n")
        self.log_view.see("end")

    def _poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "progress":
                    done, total = payload
                    self.bar.configure(maximum=max(total, 1), value=done)
                elif kind == "counts":
                    for key, num in self.cards.items():
                        num.configure(text=str(payload.get(key, 0)))
                elif kind == "done":
                    self._finished(payload)
                elif kind == "failed":
                    self._failed(payload)
                elif kind == "update":
                    self._offer_update(payload)
        except queue.Empty:
            pass
        self.after(120, self._poll)

    def _pick_input(self):
        folder = filedialog.askdirectory(title="اختر فولدر الملفات")
        if folder:
            self.input_var.set(folder)
            if not self.output_var.get().strip():
                self.output_var.set(str(Path(folder) / "_تصنيف_الأرقام_القومية"))

    def _pick_output(self):
        folder = filedialog.askdirectory(title="اختر فولدر النتيجة")
        if folder:
            self.output_var.set(folder)

    def _config(self) -> ScanConfig | None:
        input_dir = Path(self.input_var.get().strip())
        if not input_dir.is_dir():
            messagebox.showwarning(APP_NAME_AR, "اختر فولدر ملفات صحيح الأول.")
            return None
        out = self.output_var.get().strip()
        return ScanConfig(
            input_dir=input_dir,
            output_dir=Path(out) if out else input_dir / "_تصنيف_الأرقام_القومية",
            mode=self.mode_var.get(),
            move_clean=self.clean_var.get(),
            deep=self.deep_var.get(),
            file_types=self.types_var.get(),
            extract_txt=self.extract_var.get(),
            quiet=self.quiet_var.get(),
        )

    def _start(self):
        config = self._config()
        if config is None:
            return
        if config.input_dir.name.startswith("_تصنيف") or (
                config.output_dir.parent == config.input_dir
                and config.input_dir.name in (
                    "01_فيه_رقم_قومي_مؤكد", "02_محتاج_مراجعة",
                    "03_نظيف", "04_أخطاء")):
            messagebox.showwarning(
                APP_NAME_AR,
                "خلي بالك: فولدر الملفات اللي اخترته ده فولدر النتيجة نفسه، "
                "مش فولدر الملفات الأصلية. اختر فولدر الملفات اللي عاوز "
                "تفحصها (زي فولدر downloads) وجرّب تاني.")
            return
        if config.mode == "move" and not messagebox.askyesno(
                APP_NAME_AR,
                "الملفات اللي فيها رقم قومي هتتنقل لفولدر لوحدها.\n"
                "تقدر تتراجع بعدين من زرار «تراجع عن آخر نقل».\n\nنكمل؟"):
            return
        for num in self.cards.values():
            num.configure(text="0")
        self.bar.configure(value=0)
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")

        def work():
            try:
                self.organiser = Organiser(
                    config,
                    log=lambda m: self.events.put(("log", m)),
                    progress=lambda d, t, _r: (
                        self.events.put(("progress", (d, t))),
                        self.events.put(("counts", dict(self.organiser.counts))),
                    ),
                )
                self.events.put(("done", self.organiser.run()))
            except Exception as exc:
                self.events.put(("failed", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _stop(self):
        if self.organiser:
            self.organiser.stop_requested = True
            self._log("جاري الإيقاف بعد الملف الحالي…")

    def _finished(self, counts: dict):
        for key, num in self.cards.items():
            num.configure(text=str(counts.get(key, 0)))
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        messagebox.showinfo(
            APP_NAME_AR,
            f"خلص الفحص ✅\n\n🔴 مؤكد: {counts.get('confirmed', 0)}\n"
            f"🟡 مراجعة: {counts.get('probable', 0)}\n"
            f"🟢 نظيف: {counts.get('clean', 0)}\n"
            f"⚠️ أخطاء: {counts.get('error', 0)}")

    def _failed(self, message: str):
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        messagebox.showerror(APP_NAME_AR, f"حصل خطأ:\n{message}")

    def _open_output(self):
        config = self._config()
        if config is None:
            return
        config.output_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(config.output_dir)  # noqa: S606
        elif sys.platform == "darwin":
            os.system(f'open "{config.output_dir}"')
        else:
            os.system(f'xdg-open "{config.output_dir}"')

    def _undo(self):
        config = self._config()
        if config is None:
            return
        restored = undo_last(config.output_dir, log=self._log)
        messagebox.showinfo(APP_NAME_AR,
                            f"تمت إعادة {restored} ملف لمكانه الأصلي.")

    def _review(self):
        config = self._config()
        if config is None:
            return
        ReviewWindow(self, config.output_dir)


class ReviewWindow(tk.Toplevel):
    """Quick review: decide each probable file with one click."""

    def __init__(self, parent, output_dir: Path):
        super().__init__(parent)
        self.output_dir = output_dir
        self.title("مراجعة الملفات المشكوك فيها")
        self.geometry("760x460")
        self.configure(bg=BG)
        self.info = self._load_report()
        folder = output_dir / FOLDER_PROBABLE
        self.files = sorted(
            [f for f in folder.rglob("*") if f.is_file()
             and f.suffix.lower() != ".txt"]) if folder.exists() else []
        self.index = 0
        self.decided = 0
        self.head = tk.Label(self, bg=BG, fg=FG, font=("Segoe UI", 13, "bold"),
                             justify="right", anchor="e")
        self.head.pack(fill="x", padx=16, pady=(16, 4))
        self.detail = tk.Label(self, bg=BG, fg=MUTED, font=("Segoe UI", 11),
                               justify="right", anchor="e", wraplength=720)
        self.detail.pack(fill="x", padx=16, pady=4)
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=16, pady=16)
        for text, cmd, color in [
                ("🔴 فيه رقم قومي", lambda: self._decide(FOLDER_CONFIRMED), DANGER),
                ("🟢 نظيف", lambda: self._decide(FOLDER_CLEAN), "#16a34a"),
                ("⏭️ تخطي", self._skip, CARD),
                ("📂 فتح الملف", self._open, ACCENT)]:
            tk.Button(row, text=text, command=cmd, bg=color, fg="white",
                      font=("Segoe UI", 12, "bold"), relief="flat",
                      padx=14, pady=8, cursor="hand2").pack(side="right", padx=4)
        self._show()

    def _load_report(self):
        info = {}
        report = self.output_dir / "report.csv"
        if report.exists():
            import csv
            try:
                with open(report, encoding="utf-8-sig", newline="") as fh:
                    for row in csv.DictReader(fh):
                        dest = row.get("الوجهة", "")
                        if dest:
                            info[Path(dest).name] = (
                                row.get("الرقم (مخفي)", ""), row.get("الثقة", ""),
                                row.get("الأسباب", ""))
            except Exception:
                pass
        return info

    def _current(self):
        return self.files[self.index] if self.index < len(self.files) else None

    def _show(self):
        current = self._current()
        if current is None:
            self.head.configure(text="خلصت المراجعة 🎉")
            self.detail.configure(
                text=f"حسمت {self.decided} ملف. اللي اتخطى لسه في فولدر المراجعة.")
            return
        masked, score, reasons = self.info.get(current.name, ("", "", ""))
        self.head.configure(
            text=f"ملف {self.index + 1} من {len(self.files)}: {current.name}")
        extra = f"الرقم المشكوك فيه: {masked} (ثقة {score}٪)\n{reasons}" if masked else ""
        self.detail.configure(text=extra or "افتح الملف وشوفه بنفسك، وبعدين احسمه.")

    def _decide(self, folder_name):
        current = self._current()
        if current is None:
            return
        import shutil
        rel = current.relative_to(self.output_dir / FOLDER_PROBABLE)
        dest = self.output_dir / folder_name / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(dest.stem + " (مراجعة)" + dest.suffix)
        shutil.move(str(current), str(dest))
        txt = current.with_suffix(".txt")
        if txt.exists():
            shutil.move(str(txt), str(dest.with_suffix(".txt")))
        self.decided += 1
        self.index += 1
        self._show()

    def _skip(self):
        self.index += 1
        self._show()

    def _open(self):
        current = self._current()
        if current is None:
            return
        if sys.platform.startswith("win"):
            os.startfile(current)  # noqa: S606
        elif sys.platform == "darwin":
            os.system(f'open "{current}"')
        else:
            os.system(f'xdg-open "{current}"')


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
