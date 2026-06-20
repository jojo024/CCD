"""
Running build version.

In a release build (PyInstaller --onefile), the CI workflow writes the git tag
to a VERSION file and bundles it. At runtime, the file is extracted into
sys._MEIPASS and read here.

For Docker / dev runs the APP_VERSION env-var overrides the default "dev" value.
"""

import os
import sys


def _load_version() -> str:
    v = os.environ.get("APP_VERSION", "")
    if v:
        return v
    if getattr(sys, "frozen", False):
        try:
            with open(os.path.join(sys._MEIPASS, "VERSION")) as f:
                return f.read().strip()
        except OSError:
            pass
    return "dev"


VERSION: str = _load_version()


def is_release() -> bool:
    """True for tagged release builds; False for local/dev runs."""
    return VERSION not in ("", "dev")


def can_self_update() -> bool:
    """True only when running as a PyInstaller bundle with a real release version."""
    return getattr(sys, "frozen", False) and is_release()
