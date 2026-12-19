"""File storage layout and path safety.

All application-written files live under one configurable root, split into:

* ``originals/``      byte-for-byte copies of ingested source files (never modified)
* ``normalized/``     the SQLite database of normalized records
* ``converted/``      generated intermediate files (e.g. per-worksheet CSV)
* ``tmp/``            per-operation temporary directories
* ``investigations/`` one directory per investigation (JSON result + report)
* ``reports/``        exported reports

Nothing here assumes a shared or persistent filesystem beyond the root that the
caller configures; a production deployment can swap this class for one backed
by an approved storage service.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DEFAULT_ROOT_ENV = "COMPLIANCE_INVESTIGATOR_HOME"
DEFAULT_ROOT = "work-data"

ALLOWED_EXTENSIONS = {".xlsx", ".csv", ".tsv", ".json", ".txt", ".md"}
MAX_FILE_BYTES = 50 * 1024 * 1024

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class UnsafePathError(ValueError):
    """Raised when a path or name would escape its storage area."""


class UnsupportedFileError(ValueError):
    """Raised when a file type or its content is not accepted."""


def safe_component(name: str, *, max_len: int = 120) -> str:
    """Return a filesystem-safe single path component derived from ``name``.

    Rejects path separators and parent references outright rather than
    silently rewriting them, because a name containing them is suspicious.
    """
    if not name or name in {".", ".."}:
        raise UnsafePathError(f"invalid name: {name!r}")
    if "/" in name or "\\" in name or "\x00" in name:
        raise UnsafePathError(f"name may not contain path separators: {name!r}")
    cleaned = _SAFE_NAME.sub("_", name).strip("._") or "unnamed"
    return cleaned[:max_len]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "unnamed"


def safe_join(base: Path, *parts: str) -> Path:
    """Join ``parts`` under ``base`` and verify the result stays inside ``base``."""
    base_resolved = base.resolve()
    for part in parts:
        if os.path.isabs(part) or part.startswith(("/", "\\")):
            raise UnsafePathError(f"absolute path not allowed: {part!r}")
        if any(seg == ".." for seg in re.split(r"[\\/]", part)):
            raise UnsafePathError(f"parent reference not allowed: {part!r}")
    candidate = base_resolved.joinpath(*parts).resolve()
    if candidate != base_resolved and base_resolved not in candidate.parents:
        raise UnsafePathError(f"path escapes storage root: {candidate}")
    return candidate


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_input_file(path: Path) -> str:
    """Validate an input file's type, size and basic content; return its extension."""
    if not path.exists() or not path.is_file():
        raise UnsupportedFileError(f"not a regular file: {path}")
    ext = path.suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedFileError(
            f"unsupported file type {ext or '(none)'!r}; accepted: {sorted(ALLOWED_EXTENSIONS)}"
        )
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise UnsupportedFileError(f"file too large ({size} bytes > {MAX_FILE_BYTES})")
    with path.open("rb") as fh:
        sample = fh.read(4096)
    if ext == ".xlsx":
        if not sample.startswith(b"PK\x03\x04"):
            raise UnsupportedFileError("file has .xlsx extension but is not a zip/OOXML workbook")
    elif b"\x00" in sample:
        raise UnsupportedFileError("text file contains binary (NUL) bytes")
    return ext


class StorageLayout:
    """Configurable storage directories rooted at one base path."""

    SUBDIRS = ("originals", "normalized", "converted", "tmp", "investigations", "reports", "rule_lab")

    def __init__(self, root: Path | str | None = None):
        if root is None:
            root = os.environ.get(DEFAULT_ROOT_ENV, DEFAULT_ROOT)
        self.root = Path(root).resolve()

    def ensure(self) -> "StorageLayout":
        for sub in self.SUBDIRS:
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        return self

    @property
    def db_path(self) -> Path:
        return self.root / "normalized" / "investigator.sqlite"

    def dir(self, sub: str) -> Path:
        if sub not in self.SUBDIRS:
            raise UnsafePathError(f"unknown storage area: {sub}")
        return self.root / sub

    def store_original(self, src: Path, content_hash: str) -> Path:
        """Copy ``src`` into ``originals/<hash>/<name>``; identical content is stored once."""
        dest_dir = safe_join(self.dir("originals"), content_hash[:16])
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = safe_join(dest_dir, safe_component(src.name))
        if dest.exists():
            if sha256_file(dest) != content_hash:  # pragma: no cover - hash collision guard
                raise UnsafePathError(f"refusing to overwrite differing original {dest}")
            return dest
        shutil.copy2(src, dest)
        os.chmod(dest, 0o444)  # originals are read-only
        return dest

    def investigation_dir(self, investigation_id: str) -> Path:
        d = safe_join(self.dir("investigations"), safe_component(investigation_id))
        d.mkdir(parents=True, exist_ok=True)
        return d

    @contextmanager
    def temp_dir(self, prefix: str = "op") -> Iterator[Path]:
        """Unique per-operation temporary directory under ``tmp/`` (removed afterwards)."""
        self.dir("tmp").mkdir(parents=True, exist_ok=True)
        path = Path(tempfile.mkdtemp(prefix=f"{safe_component(prefix)}-", dir=self.dir("tmp")))
        try:
            yield path
        finally:
            shutil.rmtree(path, ignore_errors=True)


def write_new_file(path: Path, data: str | bytes, *, replace: bool = False) -> Path:
    """Write a file without silently overwriting.

    If ``path`` exists and ``replace`` is False, a numbered sibling
    (``name-2.ext``) is chosen instead. Writes go through a temp file and an
    atomic rename so readers never see partial content.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path
    if target.exists() and not replace:
        n = 2
        while True:
            target = path.with_name(f"{path.stem}-{n}{path.suffix}")
            if not target.exists():
                break
            n += 1
    mode = "wb" if isinstance(data, bytes) else "w"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(target.parent))
    try:
        with os.fdopen(fd, mode, **({} if mode == "wb" else {"encoding": "utf-8", "newline": ""})) as fh:
            fh.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return target
