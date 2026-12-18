"""Build the small code-only update package: update/code.b64 + version.json.
Run after bumping VERSION, then commit the update/ folder."""
import base64
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ['app_lite.py', 'core_lite.py', 'lite_ocr.py', 'updater.py']
REPO = "grandpupg-prog/national-id-shield-lite"

version_src = (ROOT / "core_lite.py").read_text(encoding="utf-8")
version = re.search(r'VERSION = "([^"]+)"', version_src).group(1)

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
    for name in FILES:
        zf.write(ROOT / name, name)
raw = buf.getvalue()

out = ROOT / "update"
out.mkdir(exist_ok=True)
(out / "code.b64").write_bytes(base64.b64encode(raw))
info = {
    "version": version,
    "sha256": hashlib.sha256(raw).hexdigest(),
    "size_kb": round(len(raw) / 1024),
    "code_url": "https://raw.githubusercontent.com/" + REPO + "/main/update/code.b64",
}
(out / "version.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
print("update package:", info)
