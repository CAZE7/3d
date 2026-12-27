"""Unit and integration tests for the non-destructive STL-to-3MF P2S builder."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

from p2s_pipeline.builder import build_p2s_3mf
from p2s_pipeline.mesh_validator import validate_mesh
from p2s_pipeline.profile_validator import validate_profile

REPO_ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_build_p2s_3mf_from_light_large_vs30_stl(tmp_path: Path) -> None:
    input_stl = REPO_ROOT / "models" / "light-large-vs30.stl"
    before_hash = _sha256(input_stl)
    out_3mf = tmp_path / "light-large-vs30_P2S_ABS.3mf"

    res = build_p2s_3mf(input_stl=input_stl, output_3mf=out_3mf)

    # Non-destructive guarantee: original STL is completely untouched
    assert _sha256(input_stl) == before_hash
    assert out_3mf.is_file()
    assert res.triangle_count == 7996

    # Archive contains required Bambu Lab / 3MF Production Extension structure
    with zipfile.ZipFile(out_3mf, "r") as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "_rels/.rels" in names
        assert "3D/3dmodel.model" in names
        assert "3D/_rels/3dmodel.model.rels" in names
        assert "3D/Objects/object_1.model" in names
        assert "Metadata/project_settings.config" in names
        assert "Metadata/model_settings.config" in names
        assert "Metadata/slice_info.config" in names

    # Generated 3MF must pass both mesh and P2S ABS profile validators
    mesh_res = validate_mesh(out_3mf)
    assert mesh_res.passed, mesh_res.errors
    assert mesh_res.metrics.is_watertight is True
    assert mesh_res.metrics.fits_build_volume is True

    profile_res = validate_profile(out_3mf)
    assert profile_res.passed, profile_res.errors


def test_builder_refuses_overwrite_without_flag(tmp_path: Path) -> None:
    input_stl = REPO_ROOT / "models" / "light-large-vs30.stl"
    out_3mf = tmp_path / "existing_P2S_ABS.3mf"
    out_3mf.write_bytes(b"existing")

    with pytest.raises(FileExistsError):
        build_p2s_3mf(input_stl=input_stl, output_3mf=out_3mf, overwrite=False)
