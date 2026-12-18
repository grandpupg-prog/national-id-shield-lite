"""Small code-only auto-update.

The EXE bundles the heavy runtime + OCR models once. Updates are just the
Python source files (a few hundred KB) fetched from the public GitHub repo,
verified by SHA-256, and stored under the user data folder. The launcher
prefers the newest downloaded code over the bundled copy.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = "grandpupg-prog/national-id-shield-lite"
APP_DIR_NAME = "NationalIdShieldLite"
VERSION_URL = "https://raw.githubusercontent.com/" + REPO + "/main/update/version.json"


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR_NAME


def updates_dir() -> Path:
    return data_dir() / "updates"


def _ver_key(v: str):
    return tuple(int(n) for n in re.findall(r"\d+", v)[:3]) or (0,)


def latest_local_update() -> Path | None:
    """Newest downloaded update folder containing runnable code, if any."""
    root = updates_dir()
    if not root.exists():
        return None
    candidates = [d for d in root.iterdir() if d.is_dir() and (d / "version.txt").exists()]
    if not candidates:
        return None
    return max(candidates, key=lambda d: _ver_key(d.name))


def fetch_latest() -> dict | None:
    try:
        req = urllib.request.Request(VERSION_URL, headers={"User-Agent": "id-shield-updater"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def is_newer(remote: str, current: str) -> bool:
    return _ver_key(remote) > _ver_key(current)


def download_and_install(info: dict) -> Path:
    """Download the small code package, verify it, and install it."""
    url = info["code_url"]
    req = urllib.request.Request(url, headers={"User-Agent": "id-shield-updater"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = base64.b64decode(resp.read())
    digest = hashlib.sha256(raw).hexdigest()
    if digest != info["sha256"]:
        raise ValueError("ملف التحديث تالف (بصمة غير مطابقة)")
    dest = updates_dir() / info["version"]
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in zf.namelist():
            if name.endswith(".py"):  # code only, never anything else
                (dest / Path(name).name).write_bytes(zf.read(name))
    (dest / "version.txt").write_text(info["version"], encoding="utf-8")
    return dest


def restart() -> None:
    import subprocess
    # Clear PyInstaller onefile markers so the new process extracts its own
    # temp folder instead of reusing (and losing) this process's one.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("_MEIPASS", "_PYI"))}
    subprocess.Popen([sys.executable] + sys.argv[1:], env=env)
    os._exit(0)
