from __future__ import annotations

import os
import sys
from pathlib import Path


LOCAL_BROWSER_USE_ZIP = Path("/home/irfan/Downloads/browser-use-main 2(1).zip")
LOCAL_BROWSER_USE_DIR = Path("data/vendor/browser-use-main")


def prepare_browser_use_bundle() -> Path | None:
    if LOCAL_BROWSER_USE_DIR.exists():
        package_root = LOCAL_BROWSER_USE_DIR
    elif LOCAL_BROWSER_USE_ZIP.exists():
        try:
            import zipfile

            LOCAL_BROWSER_USE_DIR.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(LOCAL_BROWSER_USE_ZIP) as zf:
                zf.extractall(LOCAL_BROWSER_USE_DIR.parent)
            package_root = LOCAL_BROWSER_USE_DIR
        except Exception:
            return None
    else:
        return None

    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))
    os.environ.setdefault("BROWSER_USE_SETUP_LOGGING", "false")
    return package_root
