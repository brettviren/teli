"""Writing a config file back, only if it is still valid."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from pathlib import Path


def save(path: Path | str, text: str, check: Callable[[str], object]) -> None:
    """Replace the file by ``text`` in one step, once ``check(text)`` has not raised.

    A symlink stays one, and its target keeps its mode.  Edit the text of the
    file itself (tomlkit keeps comments and layout), never values from a model:
    those have defaults and tags mixed in.  For ``check``, load with the new text:

        save(path, text, lambda t: schema.load(path, shared=[hosts], texts={path: t}))
    """
    check(text)
    real = Path(path).expanduser().resolve()
    real.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, real.stat().st_mode & 0o7777 if real.exists() else 0o600)
        os.replace(tmp, real)
    except BaseException:
        os.unlink(tmp)
        raise
