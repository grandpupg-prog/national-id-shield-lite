# -*- mode: python ; coding: utf-8 -*-
# Lite build: no Qt, no OpenCV, no PyMuPDF — Tkinter + ONNX Runtime only.
from PyInstaller.utils.hooks import collect_all

datas = [("assets", "assets"), ("models", "models")]
binaries = []
hiddenimports = []
for pkg in ("onnxruntime", "pypdfium2"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    ["app_lite.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["PySide6", "PyQt6", "cv2", "rapidocr", "fitz", "pymupdf",
              "matplotlib", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="NationalIdShieldLite",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/icon.ico",
)
