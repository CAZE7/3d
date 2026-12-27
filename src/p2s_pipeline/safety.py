"""Security helpers for safely parsing untrusted 3MF archives and XML payloads.

Per AGENTS.md, uploaded models and accompanying files are strictly untrusted data:
- Never extract archive entries to disk or execute embedded scripts/macros.
- Reject ZIP path traversal entries and oversized decompressed payloads (zip bombs).
- Reject XML DTD / ENTITY declarations before parsing (XXE / entity expansion protection).
"""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

# Conservative limits to guard against zip bombs while supporting large 3D meshes.
MAX_ZIP_ENTRY_BYTES = 128 * 1024 * 1024  # 128 MB per entry
MAX_ZIP_TOTAL_BYTES = 512 * 1024 * 1024  # 512 MB total uncompressed across inspected archive
MAX_ZIP_ENTRIES = 10_000

_FORBIDDEN_XML_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)


class UnsafeArchiveError(ValueError):
    """Raised when a ZIP/3MF archive violates safety invariants."""


class UnsafeXmlError(ValueError):
    """Raised when an XML payload contains forbidden constructs (DTD/ENTITY)."""


def validate_zip_member_name(name: str) -> None:
    """Ensure a ZIP entry name does not attempt path traversal or absolute paths."""
    if not name:
        raise UnsafeArchiveError("Archive contains an empty member name.")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise UnsafeArchiveError(f"Archive member uses an absolute path: {name!r}")
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        raise UnsafeArchiveError(f"Archive member attempts path traversal: {name!r}")


def open_safe_zip(path: Path) -> zipfile.ZipFile:
    """Open a ZIP/3MF archive read-only and validate its directory metadata."""
    zf = zipfile.ZipFile(path, mode="r")
    try:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise UnsafeArchiveError(
                f"Archive exceeds maximum entry count ({len(infos)} > {MAX_ZIP_ENTRIES})."
            )
        total_uncompressed = 0
        for info in infos:
            validate_zip_member_name(info.filename)
            if info.file_size > MAX_ZIP_ENTRY_BYTES:
                raise UnsafeArchiveError(
                    f"Archive member {info.filename!r} exceeds max uncompressed size "
                    f"({info.file_size} > {MAX_ZIP_ENTRY_BYTES} bytes)."
                )
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_ZIP_TOTAL_BYTES:
                raise UnsafeArchiveError(
                    f"Archive total uncompressed size exceeds limit "
                    f"({total_uncompressed} > {MAX_ZIP_TOTAL_BYTES} bytes)."
                )
        return zf
    except Exception:
        zf.close()
        raise


def read_safe_zip_member(
    zf: zipfile.ZipFile,
    member_name: str,
    max_bytes: int = MAX_ZIP_ENTRY_BYTES,
) -> bytes:
    """Read a single ZIP member into memory with a strict byte limit."""
    clean_name = member_name.lstrip("/")
    validate_zip_member_name(clean_name)
    info = zf.getinfo(clean_name)
    if info.file_size > max_bytes:
        raise UnsafeArchiveError(
            f"Archive member {clean_name!r} exceeds read limit ({info.file_size} > {max_bytes})."
        )
    with zf.open(info, "r") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UnsafeArchiveError(
            f"Archive member {clean_name!r} decompressed beyond limit ({max_bytes} bytes)."
        )
    return data


def parse_safe_xml(data: bytes) -> ET.Element:
    """Parse XML bytes after rejecting DTD and ENTITY declarations."""
    if _FORBIDDEN_XML_RE.search(data):
        raise UnsafeXmlError("XML payload contains forbidden DOCTYPE or ENTITY declaration.")
    return ET.fromstring(data)
