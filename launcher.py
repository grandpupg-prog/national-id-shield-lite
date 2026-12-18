"""EXE entry point: run the newest downloaded code update if present,
otherwise the bundled code. Keeps the heavy EXE download one-time only."""
import sys

import updater

_update = updater.latest_local_update()
if _update is not None:
    sys.path.insert(0, str(_update))
    # Re-import updater from the update folder: the bundled copy imported
    # above would otherwise stay cached in sys.modules and any updater.py
    # fix shipped in a code update would never take effect.
    del sys.modules["updater"]
    import updater  # noqa: F401

from app_lite import main

if __name__ == "__main__":
    main()
