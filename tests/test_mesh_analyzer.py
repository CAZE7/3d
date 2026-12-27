"""Unit-Tests für Geometrie-Analyse, Mesh-Reparatur und Druckbarkeitsdiagnose."""

from __future__ import annotations

import numpy as np
import pytest
import trimesh

from p2s_optimizer.mesh_analyzer import analyze_and_repair_mesh
from p2s_optimizer.profiles import P2S_BED_CENTER_XY


def test_grounding_and_bed_centering() -> None:
    box = trimesh.creation.box(extents=[40.0, 20.0, 10.0])
    box.apply_translation([-50.0, 10.0, 17.5])

    res = analyze_and_repair_mesh(box)
    assert res.after.is_watertight
    assert pytest.approx(res.after.bounds_min_mm[2], abs=1e-4) == 0.0
    center_x = (res.after.bounds_min_mm[0] + res.after.bounds_max_mm[0]) / 2.0
    center_y = (res.after.bounds_min_mm[1] + res.after.bounds_max_mm[1]) / 2.0
    assert pytest.approx(center_x, abs=1e-4) == P2S_BED_CENTER_XY[0]
    assert pytest.approx(center_y, abs=1e-4) == P2S_BED_CENTER_XY[1]
    assert res.diagnostics.fits_build_volume
    assert res.diagnostics.fits_with_brim


def test_hole_filling_and_normal_repair() -> None:
    box = trimesh.creation.box(extents=[30.0, 30.0, 30.0])
    # Ein Dreieck entfernen -> offenes Loch
    open_faces = box.faces[:-1].copy()
    # Normalen absichtlich invertieren
    open_faces = open_faces[:, ::-1]
    broken = trimesh.Trimesh(vertices=box.vertices.copy(), faces=open_faces, process=False)
    assert not broken.is_watertight

    res = analyze_and_repair_mesh(broken)
    assert res.before.is_watertight is False
    assert res.after.is_watertight is True
    assert res.after.is_winding_consistent is True
    assert res.holes_filled is True
    assert res.mesh.volume > 0


def test_duplicate_and_degenerate_face_cleanup() -> None:
    box = trimesh.creation.box(extents=[20.0, 20.0, 20.0])
    # Doppeltes Dreieck + degeneriertes Dreieck (v0, v0, v1) hinzufügen
    dup_face = box.faces[0:1]
    deg_face = np.array([[0, 0, 1]], dtype=int)
    dirty_faces = np.vstack([box.faces, dup_face, deg_face])
    dirty = trimesh.Trimesh(vertices=box.vertices.copy(), faces=dirty_faces, process=False)

    res = analyze_and_repair_mesh(dirty)
    assert res.duplicate_faces_removed >= 1
    assert res.degenerate_faces_removed >= 1
    assert res.after.faces == len(box.faces)
    assert res.after.is_watertight


def test_build_volume_overflow_detected() -> None:
    oversized = trimesh.creation.box(extents=[280.0, 50.0, 40.0])
    res = analyze_and_repair_mesh(oversized)

    assert res.diagnostics.fits_build_volume is False
    assert res.diagnostics.fits_with_brim is False
    assert any("X" in axis for axis in res.diagnostics.overflow_axes)
    assert any("Bauraum" in w for w in res.diagnostics.warnings_de)


def test_overhang_detection_recommends_support() -> None:
    # T-förmige Geometrie mit klar überhängender Unterseite (z > 0)
    stem = trimesh.creation.box(extents=[10.0, 10.0, 20.0])
    stem.apply_translation([0.0, 0.0, 10.0])
    cap = trimesh.creation.box(extents=[50.0, 50.0, 6.0])
    cap.apply_translation([0.0, 0.0, 23.0])
    t_shape = trimesh.util.concatenate([stem, cap])

    res = analyze_and_repair_mesh(t_shape)
    assert res.diagnostics.overhang_area_pct > 5.0
    assert res.diagnostics.overhang_face_count > 0
    assert res.diagnostics.support_recommended is True


def test_thin_wall_diagnostics_flags_ultra_thin_plate() -> None:
    thin_plate = trimesh.creation.box(extents=[40.0, 40.0, 0.45])
    res = analyze_and_repair_mesh(thin_plate)

    assert res.diagnostics.estimated_min_thickness_mm is not None
    assert res.diagnostics.estimated_min_thickness_mm < 0.80
    assert res.diagnostics.thin_wall_risk is True
    assert any("Dünnwand" in w for w in res.diagnostics.warnings_de)


def test_auto_orient_lays_tall_thin_box_flat() -> None:
    # Schmaler, hoher Quader stehend (10 × 10 × 80 mm) -> sollte flachgelegt werden
    tall = trimesh.creation.box(extents=[10.0, 10.0, 80.0])
    res = analyze_and_repair_mesh(tall, auto_orient=True)

    assert res.auto_oriented is True
    assert res.after.extents_mm[2] < 20.0
    assert pytest.approx(res.after.bounds_min_mm[2], abs=1e-4) == 0.0
