"""Security tests verifying untrusted XML and ZIP archive hardening."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from p2s_pipeline.safety import (
    UnsafeArchiveError,
    UnsafeXmlError,
    open_safe_zip,
    parse_safe_xml,
)


def test_parse_safe_xml_rejects_doctype_and_entity() -> None:
    xxe_payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<model>&xxe;</model>"
    )
    with pytest.raises(UnsafeXmlError):
        parse_safe_xml(xxe_payload)


def test_open_safe_zip_rejects_path_traversal(tmp_path: Path) -> None:
    bad_zip = tmp_path / "traversal.3mf"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../evil.txt", "boom")

    with pytest.raises(UnsafeArchiveError):
        open_safe_zip(bad_zip)
