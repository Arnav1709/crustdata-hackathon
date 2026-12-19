import hashlib
import mimetypes
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.config import settings

_UNSAFE = re.compile(r"[^\w.\-]+")


@dataclass
class StoredFile:
    path: Path
    sha256: str
    size: int
    filename: str
    mime: str


def safe_name(filename: str) -> str:
    name = _UNSAFE.sub("_", Path(filename or "file").name).strip("._") or "file"
    return name[-80:]


def save_upload(data: bytes, filename: str) -> StoredFile:
    """Writes to DATA_DIR/uploads/<date>/<sha16>-<safe name>; same bytes + name reuse one file."""
    sha = hashlib.sha256(data).hexdigest()
    name = safe_name(filename)
    folder = settings.DATA_DIR / "uploads" / date.today().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sha[:16]}-{name}"
    if not path.exists():
        path.write_bytes(data)
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return StoredFile(path=path, sha256=sha, size=len(data), filename=filename or name, mime=mime)
