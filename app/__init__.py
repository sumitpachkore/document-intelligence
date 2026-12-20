"""Loads settings from a .env file in the project folder, if there is one.

Values already set in the environment win, so a key set in a hosting dashboard is never overridden by a local file.
"""

import os
from pathlib import Path

_ENV = Path(__file__).resolve().parent.parent / ".env"

if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8-sig").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _key, _value = _line.split("=", 1)
        _key, _value = _key.strip(), _value.strip().strip('"').strip("'")
        if _key and _value and _key not in os.environ:
            os.environ[_key] = _value
