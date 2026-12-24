"""Cross-platform advisory file lock and atomic JSON write helpers."""

from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, IO, Iterator

try:
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None

try:
    import msvcrt as _msvcrt
except ImportError:  # POSIX
    _msvcrt = None


def _lock_handle(handle: IO[Any]) -> None:
    if _fcntl is not None:
        _fcntl.flock(handle.fileno(), _fcntl.LOCK_EX)
        return
    if _msvcrt is not None:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(" ")
            handle.flush()
        for attempt in range(30):
            handle.seek(0)
            try:
                _msvcrt.locking(handle.fileno(), _msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if attempt == 29:
                    handle.seek(0)
                    _msvcrt.locking(handle.fileno(), _msvcrt.LK_LOCK, 1)
                    return
                time.sleep(0.05)


def _unlock_handle(handle: IO[Any]) -> None:
    if _fcntl is not None:
        _fcntl.flock(handle.fileno(), _fcntl.LOCK_UN)
        return
    if _msvcrt is not None:
        handle.seek(0)
        try:
            _msvcrt.locking(handle.fileno(), _msvcrt.LK_UNLCK, 1)
        except OSError:
            pass


class ReentrantFileLock:
    """Process-wide reentrant lock backed by a sibling `.lock` file."""

    def __init__(self, target_path: Path) -> None:
        self._target_path = target_path
        self._lock_fd: IO[str] | None = None
        self._lock_count = 0

    @contextmanager
    def acquire(self) -> Iterator[None]:
        if self._lock_count == 0:
            self._target_path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self._target_path.with_name(self._target_path.name + ".lock")
            handle = lock_path.open("a+", encoding="utf-8")
            try:
                _lock_handle(handle)
            except Exception:
                handle.close()
                raise
            self._lock_fd = handle
        self._lock_count += 1
        try:
            yield
        finally:
            self._lock_count -= 1
            if self._lock_count <= 0:
                self._lock_count = 0
                handle = self._lock_fd
                self._lock_fd = None
                if handle is not None:
                    try:
                        _unlock_handle(handle)
                    finally:
                        handle.close()


def atomic_write_json(path: Path, payload: Any, *, trailing_newline: bool = False) -> None:
    """Write JSON to a unique sibling temp file and atomically replace `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.stem}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            if trailing_newline:
                fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
