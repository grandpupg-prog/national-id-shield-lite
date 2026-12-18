"""Restore binary assets from base64 text files (assets/*.b64)."""
import base64
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"


def main():
    for b64 in ASSETS.glob("*.b64"):
        target = ASSETS / b64.name[:-4]
        if not target.exists():
            target.write_bytes(base64.b64decode(b64.read_text()))
            print("restored", target.name)


if __name__ == "__main__":
    main()
