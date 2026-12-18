"""Lightweight local AI OCR engine.

Runs the PP-OCR detection model + Arabic recognition model directly on
ONNX Runtime with numpy/Pillow only — no OpenCV, no RapidOCR, no Qt.
That is what makes the Lite EXE a fraction of the full version's size.

Pipeline: DBNet text detection -> axis-aligned line boxes (connected
components) -> CTC recognition per line. Rotated pages are handled by
the caller trying whole-image rotations.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image


def _models_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "models"


class LiteOcrEngine:
    def __init__(self, log: Optional[Callable[[str], None]] = None,
                 quiet: bool = False):
        self._det = None
        self._rec = None
        self._chars: list[str] = []
        self._log = log or (lambda _m: None)
        self._quiet = quiet

    def _ensure(self):
        if self._det is not None:
            return
        self._log("جاري تجهيز محرك القراءة الخفيف...")
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = (2 if self._quiet else
                                     max(1, (os.cpu_count() or 2) - 1))
        models = _models_dir()
        self._det = ort.InferenceSession(
            str(models / "det.onnx"), sess_options=opts,
            providers=["CPUExecutionProvider"])
        self._rec = ort.InferenceSession(
            str(models / "arabic_rec.onnx"), sess_options=opts,
            providers=["CPUExecutionProvider"])
        meta = self._rec.get_modelmeta().custom_metadata_map
        self._chars = meta.get("character", "").split("\n")
        self._log("محرك القراءة جاهز.")

    # ---------------------------------------------------------- detection
    def _detect_boxes(self, img: Image.Image):
        w, h = img.size
        longest = max(w, h)
        if longest > 1280:
            scale = 1280 / longest
        elif longest < 900:
            scale = 1200 / max(longest, 1)
        else:
            scale = 1.0
        nw = max(32, int(w * scale) // 32 * 32)
        nh = max(32, int(h * scale) // 32 * 32)
        resized = img.resize((nw, nh))
        arr = np.asarray(resized).astype(np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        x = ((arr - mean) / std).transpose(2, 0, 1)[None]
        prob = self._det.run(None, {"x": x})[0][0, 0]
        boxes = self._components(prob > 0.3, prob)
        sx, sy = w / nw, h / nh
        out = []
        for x0, y0, x1, y1, score in boxes:
            bw, bh = (x1 - x0) * sx, (y1 - y0) * sy
            if bw < 8 or bh < 6:
                continue
            pad_x, pad_y = bh * 0.35, bh * 0.25
            out.append((max(0, x0 * sx - pad_x), max(0, y0 * sy - pad_y),
                        min(w, x1 * sx + pad_x), min(h, y1 * sy + pad_y)))
        out.sort(key=lambda b: (b[1], b[0]))
        return out

    @staticmethod
    def _components(mask: np.ndarray, prob: np.ndarray):
        """Connected components via row runs + union-find (no OpenCV)."""
        parent: list[int] = []
        runs = []

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        height, width = mask.shape
        prev = []
        for y in range(height):
            row = mask[y]
            cur = []
            x = 0
            while x < width:
                if row[x]:
                    x0 = x
                    while x < width and row[x]:
                        x += 1
                    rid = len(parent)
                    parent.append(rid)
                    runs.append((y, x0, x - 1, rid))
                    cur.append((x0, x - 1, rid))
                    for px0, px1, pid in prev:
                        if px0 <= x + 1 and x0 <= px1 + 2:
                            union(rid, pid)
                else:
                    x += 1
            prev = cur
        groups: dict[int, list] = {}
        for y, x0, x1, rid in runs:
            g = groups.setdefault(find(rid), [10**9, 10**9, -1, -1, 0])
            g[0] = min(g[0], x0)
            g[1] = min(g[1], y)
            g[2] = max(g[2], x1)
            g[3] = max(g[3], y)
            g[4] += x1 - x0 + 1
        return [(g[0], g[1], g[2], g[3], 1.0)
                for g in groups.values() if g[4] >= 30]

    # -------------------------------------------------------- recognition
    def _recognise(self, crop: Image.Image) -> str:
        w, h = crop.size
        if w == 0 or h == 0:
            return ""
        if h > w * 1.5:  # vertical line
            crop = crop.rotate(-90, expand=True)
            w, h = crop.size
        target_h = 48
        target_w = max(16, min(1600, int(w * target_h / h)))
        resized = crop.resize((target_w, target_h))
        arr = np.asarray(resized).astype(np.float32) / 255.0
        x = ((arr - 0.5) / 0.5).transpose(2, 0, 1)[None]
        out = self._rec.run(None, {"x": x})[0][0]
        idx = out.argmax(axis=1)
        chars, prev = [], -1
        for i in idx:
            if i != prev and i != 0 and i - 1 < len(self._chars):
                chars.append(self._chars[i - 1])
            prev = i
        return "".join(chars)

    # -------------------------------------------------------------- public
    def read_image(self, image) -> str:
        self._ensure()
        if isinstance(image, (str, Path)):
            img = Image.open(image).convert("RGB")
        else:
            img = image.convert("RGB")
        lines = []
        for x0, y0, x1, y1 in self._detect_boxes(img):
            text = self._recognise(img.crop((int(x0), int(y0), int(x1), int(y1))))
            if text.strip():
                lines.append(text)
        return "\n".join(lines)
