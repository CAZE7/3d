"""Unit and integration tests for STL and 3MF mesh validation."""

from __future__ import annotations

import struct
from pathlib import Path

from p2s_pipeline.mesh_validator import P2S_BUILD_VOLUME_MM, validate_mesh

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_binary_stl(path: Path, triangles: list[tuple[tuple[float, float, float], ...]]) -> None:
    header = b"synthetic-stl".ljust(80, b"\x00")
    buf = bytearray(header)
    buf.extend(struct.pack("<I", len(triangles)))
    for v1, v2, v3 in triangles:
        buf.extend(struct.pack("<12fH", 0.0, 0.0, 0.0, *v1, *v2, *v3, 0))
    path.write_bytes(bytes(buf))


def _write_ascii_stl(path: Path, triangles: list[tuple[tuple[float, float, float], ...]]) -> None:
    lines = ["solid cube"]
    for v1, v2, v3 in triangles:
        lines.append("  facet normal 0 0 0")
        lines.append("    outer loop")
        for v in (v1, v2, v3):
            lines.append(f"      vertex {v[0]} {v[1]} {v[2]}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append("endsolid cube")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _cube_triangles(sx: float = 20.0, sy: float = 20.0, sz: float = 20.0) -> list[tuple[tuple[float, float, float], ...]]:
    """Outward-oriented watertight rectangular prism resting on Z=0."""
    p000 = (0.0, 0.0, 0.0)
    p100 = (sx, 0.0, 0.0)
    p110 = (sx, sy, 0.0)
    p010 = (0.0, sy, 0.0)
    p001 = (0.0, 0.0, sz)
    p101 = (sx, 0.0, sz)
    p111 = (sx, sy, sz)
    p011 = (0.0, sy, sz)
    return [
        # Bottom (z=0, normal -Z)
        (p000, p010, p110),
        (p000, p110, p100),
        # Top (z=sz, normal +Z)
        (p001, p101, p111),
        (p001, p111, p011),
        # Front (y=0, normal -Y)
        (p000, p100, p101),
        (p000, p101, p001),
        # Back (y=sy, normal +Y)
        (p010, p011, p111),
        (p010, p111, p110),
        # Left (x=0, normal -X)
        (p000, p001, p011),
        (p000, p011, p010),
        # Right (x=sx, normal +X)
        (p100, p110, p111),
        (p100, p111, p101),
    ]


def test_watertight_binary_and_ascii_cube(tmp_path: Path) -> None:
    tris = _cube_triangles(20.0, 30.0, 10.0)
    bin_stl = tmp_path / "cube_bin.stl"
    asc_stl = tmp_path / "cube_asc.stl"
    _write_binary_stl(bin_stl, tris)
    _write_ascii_stl(asc_stl, tris)

    for stl_path in (bin_stl, asc_stl):
        res = validate_mesh(stl_path)
        assert res.passed, res.errors
        assert res.metrics.is_watertight is True
        assert res.metrics.non_manifold_edge_count == 0
        assert res.metrics.degenerate_triangle_count == 0
        assert res.metrics.fits_build_volume is True
        assert res.metrics.dimensions_mm == (20.0, 30.0, 10.0)
        assert abs(res.metrics.bed_contact_area_mm2 - 600.0) < 1e-3
        assert res.metrics.overhang_45_ratio == 0.0
        assert res.metrics.overhang_60_ratio == 0.0


def test_open_mesh_fails_watertightness(tmp_path: Path) -> None:
    tris = _cube_triangles(20.0, 20.0, 20.0)[:-1]  # remove one face -> open boundary
    stl = tmp_path / "open_box.stl"
    _write_binary_stl(stl, tris)

    res = validate_mesh(stl)
    assert not res.passed
    assert res.metrics.is_watertight is False
    assert res.metrics.boundary_edge_count > 0
    assert any("not watertight" in e for e in res.errors)


def test_non_manifold_edge_detected(tmp_path: Path) -> None:
    tris = _cube_triangles(20.0, 20.0, 20.0)
    # Add an extra fin triangle sharing edge (0,0,0)-(20,0,0) -> 3 incident faces
    tris.append(((0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (10.0, -10.0, 5.0)))
    stl = tmp_path / "non_manifold.stl"
    _write_binary_stl(stl, tris)

    res = validate_mesh(stl)
    assert not res.passed
    assert res.metrics.non_manifold_edge_count >= 1
    assert any("non-manifold" in e for e in res.errors)


def test_degenerate_triangle_detected(tmp_path: Path) -> None:
    tris = _cube_triangles(10.0, 10.0, 10.0)
    tris.append(((0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (10.0, 0.0, 0.0)))  # collinear zero-area
    stl = tmp_path / "degenerate.stl"
    _write_binary_stl(stl, tris)

    res = validate_mesh(stl)
    assert not res.passed
    assert res.metrics.degenerate_triangle_count == 1
    assert any("degenerate" in e for e in res.errors)


def test_oversized_mesh_exceeds_p2s_build_volume(tmp_path: Path) -> None:
    tris = _cube_triangles(P2S_BUILD_VOLUME_MM[0] + 10.0, 50.0, 20.0)
    stl = tmp_path / "oversized.stl"
    _write_binary_stl(stl, tris)

    res = validate_mesh(stl)
    assert not res.passed
    assert res.metrics.fits_build_volume is False
    assert any("build volume" in e for e in res.errors)


def test_real_repo_models_mesh_checks() -> None:
    staufach = validate_mesh(REPO_ROOT / "models" / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf")
    assert staufach.passed, staufach.errors
    assert staufach.metrics.is_watertight is True
    assert staufach.metrics.fits_build_volume is True

    perfekt = validate_mesh(
        REPO_ROOT / "models" / "Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf"
    )
    assert perfekt.passed, perfekt.errors
    assert perfekt.metrics.plate_count == 2
    assert perfekt.metrics.is_watertight is True
    assert perfekt.metrics.fits_build_volume is True

    light_stl = validate_mesh(REPO_ROOT / "models" / "light-large-vs30.stl")
    assert light_stl.passed, light_stl.errors
    assert light_stl.metrics.is_watertight is True
    assert light_stl.metrics.fits_build_volume is True
