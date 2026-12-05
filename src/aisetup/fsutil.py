"""File helpers shared by the modules that write into a project."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .errors import AstError


def write_atomic(path: Path, text: str) -> None:
    """Write `text` to `path` so a crash leaves either the old file or the new one, never half."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        else:
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def check_inside(root: Path, rel: str, what: str) -> None:
    """Refuse a project-relative path that would point outside `root`.

    The path itself may be a symlink (it is removed or replaced, never followed), but no
    folder on the way to it may lead outside the project.
    """
    p = Path(rel)
    if not rel or p.is_absolute() or ".." in p.parts or p.name in ("", "."):
        raise AstError(f"{what} is outside the project: {rel!r}")
    base = root.resolve()
    parent = (root / p).parent.resolve()
    if parent != base and base not in parent.parents:
        raise AstError(f"{what} is outside the project: {rel!r}")
