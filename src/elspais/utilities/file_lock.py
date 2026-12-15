"""One exclusive lock on a file, shared by every writer that needs one."""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path


@contextlib.contextmanager
def exclusive(lock_path: Path):
    """Hold an exclusive lock on *lock_path* for the block.

    The platform's file lock where it has one; elsewhere a lock file created
    exclusively, waited on for a bounded time.
    """
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is not None:
        with open(lock_path, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield
        return
    marker = lock_path.with_suffix(lock_path.suffix + ".held")
    deadline = time.monotonic() + 30.0
    while True:
        try:
            os.close(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666))
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                raise OSError(
                    f"{marker} is held by another process; remove it if none is"
                ) from None
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(marker)
