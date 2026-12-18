@echo off
chcp 65001 >nul
echo Building National ID Shield Lite EXE...
python -m pip install --upgrade pip
python -m pip install -r requirements-build.txt
if not exist models\det.onnx powershell -Command "New-Item -ItemType Directory -Force models | Out-Null; Invoke-WebRequest 'https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/det/PP-OCRv6_det_small.onnx' -OutFile models/det.onnx; Invoke-WebRequest 'https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/arabic_PP-OCRv5_rec_mobile.onnx' -OutFile models/arabic_rec.onnx"
python tools\restore_assets.py
python -m PyInstaller --noconfirm NationalIdShieldLite.spec
echo.
echo Done: dist\NationalIdShieldLite.exe
pause
