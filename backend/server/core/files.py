"""The app's file store (backlog 917): pictures a person gives the app, a playground chat's first.

**The bytes** are kept once, by their SHA-256, under the app's data root: ``<JSW_DATA_ROOT>/files/<ab>/<sha256><.ext>``
(``path_of``), never in Postgres or git. The extension is the checked type's, not the sent name's: claude's Read tells a
picture by it. **The row** (``StoredFile``) is one file as someone gave it: its name, type, size, hash and one caption.
The same picture given again is a second row, with its own caption, on the same bytes. A row says nothing of where it is
used: **what uses a file points at it** (``Run.files``: a chat turn's pictures), so a new place is a new reference.

Images only for now (``IMAGE_TYPES``), told by their first bytes, never by the name or the type they were sent with, and
never SVG (it can hold a script); ``SIZE_MAX`` each. ``check`` reads and refuses before anything is kept; ``keep`` writes
the bytes, then the row, in its caller's transaction: when that rolls back no row is left, and bytes no row names are
only found again by the same picture. Nothing deletes a file: a chat is kept, and its session may read it again.

Station-local: an instance's copied rows name bytes only the main app has (``./stack`` doesn't copy them), so
``payload`` says ``missing``.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from .models import StoredFile

SIZE_MAX = 10 * 1024 * 1024
NAME_MAX = 200
IMAGE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}


class FileRefused(ValueError):
    pass


@dataclass(frozen=True)
class Checked:
    """A file read and accepted (``check``), not kept yet."""

    name: str
    type: str
    data: bytes


def image_type(data: bytes) -> str:
    """The image's type by its first bytes; "" when they are none of ``IMAGE_TYPES``."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def clean_name(name) -> str:
    """A sent file's name as one safe line: no folder, no control or invisible character (it goes into a prompt)."""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in base if not unicodedata.category(c).startswith(("C", "Zl", "Zp"))).strip()[:NAME_MAX] or "image"


def check(upload) -> Checked:
    """An uploaded image (Django's ``UploadedFile``), read; :class:`FileRefused` with the reason."""
    name = clean_name(upload.name)
    if upload.size > SIZE_MAX:
        raise FileRefused(f"{name} is larger than {SIZE_MAX // (1024 * 1024)} MB")
    data = upload.read()
    if not (kind := image_type(data)):
        raise FileRefused(f"{name} isn't a PNG, JPEG, GIF or WebP image")
    return Checked(name=name, type=kind, data=data)


def path_of(file: StoredFile) -> Path:
    return Path(settings.JSW_DATA_ROOT) / "files" / file.sha256[:2] / f"{file.sha256}{IMAGE_TYPES[file.type]}"


def keep(checked: Checked, *, caption: str = "") -> StoredFile:
    """The file's bytes on disk (once per hash) and its row. :class:`FileRefused` when they can't be written."""
    file = StoredFile(sha256=hashlib.sha256(checked.data).hexdigest(), name=checked.name, type=checked.type,
                      size=len(checked.data), caption=caption)
    path = path_of(file)
    try:
        if not path.is_file() or path.stat().st_size != file.size:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, partial = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(checked.data)
                os.replace(partial, path)  # whole or not at all, also beside another writer of the same picture
            except BaseException:
                Path(partial).unlink(missing_ok=True)
                raise
    except OSError as exc:
        raise FileRefused(f"{checked.name} could not be kept: {exc.strerror or exc}") from None
    file.save()
    return file


def payload(file: StoredFile, url: str) -> dict:
    """A file as a reader gets it; ``missing``: its bytes aren't on this machine (an instance's copied row)."""
    return {"id": file.pk, "name": file.name, "type": file.type, "size": file.size, "url": url,
            "missing": not path_of(file).is_file()}
