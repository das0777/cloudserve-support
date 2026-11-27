"""CloudServe support triage system."""

import sys as _sys

# Windows consoles and redirected output default to a legacy code page that cannot encode
# characters such as "≥" or "…" used in reports; printing them would crash a run.
if _sys.platform == "win32":
    for _stream in (_sys.stdout, _sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
