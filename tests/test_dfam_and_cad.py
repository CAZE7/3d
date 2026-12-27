"""Unit- und Integrationstests für DfAM-Strukturoptimierung, CAD (.step/.stp) und Modell-Hooks."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

from p2s_optimizer.cad_backend import (
    CadLoadResult,
    CadOptions,
    discover_model_hook,
)
from p2s_optimizer.dfam_optimizer import (
    DfamConfig,
    analyze_structural_dfam,
    apply_shrinkage_compensation,
    evaluate_and_select_orientation,
    flatten_mesh_base,
)
from p2s_optimizer.mesh_analyzer import analyze_and_repair_mesh
from p2s_optimizer.pipeline import optimize_file
from p2s_optimizer.reporter import render_json_report, render_markdown_report
from p2s_optimizer.threemf_io import load_model

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "optimize_p2s.py"


def _make_l_bracket_mesh() -> trimesh.Trimesh:
    """Erzeugt ein wasserdichtes L-Winkel-Mesh mit einer scharfen 90°-Innenkante (Kerbspannung)."""
    # 2D-L-Profil im XY-Schnitt, extrudiert entlang Z (Höhe 20 mm)
    from shapely.geometry import Polygon  # optional; fallback auf manuelle Extrusion

    poly = Polygon([(0, 0), (40, 0), (40, 8), (8, 8), (8, 40), (0, 40)])
    return trimesh.creation.extrude_polygon(poly, height=20.0)


def _make_l_bracket_numpy() -> trimesh.Trimesh:
    """Wasserdichtes L-Winkel-Mesh ohne optionale Shapely-Abhängigkeit (rein NumPy/Trimesh)."""
    # 2D-L-Profil mit 6 Eckpunkten (CCW), 4 Dreiecke je Boden/Deckel + 12 Seitendreiecke
    pts_2d = np.array(
        [
            [0.0, 0.0],    # 0
            [40.0, 0.0],   # 1
            [40.0, 10.0],  # 2
            [10.0, 10.0],  # 3 (scharfe 90°-Innenkante!)
            [10.0, 40.0],  # 4
            [0.0, 40.0],   # 5
        ],
        dtype=float,
    )
    h = 25.0
    bottom = np.column_stack([pts_2d, np.zeros(6)])
    top = np.column_stack([pts_2d, np.full(6, h)])
    verts = np.vstack([bottom, top])

    # Deckel (Z = h, Normale +Z, CCW)
    top_tris = [
        [6, 7, 8],
        [6, 8, 9],
        [6, 9, 10],
        [6, 10, 11],
    ]
    # Boden (Z = 0, Normale -Z, CW)
    bot_tris = [
        [0, 2, 1],
        [0, 3, 2],
        [0, 4, 3],
        [0, 5, 4],
    ]
    side_tris = []
    for i in range(6):
        j = (i + 1) % 6
        side_tris.append([i, j, j + 6])
        side_tris.append([i, j + 6, i + 6])

    mesh = trimesh.Trimesh(
        vertices=verts,
        faces=np.array(bot_tris + top_tris + side_tris, dtype=int),
        process=True,
    )
    trimesh.repair.fix_normals(mesh)
    assert mesh.is_watertight
    return mesh


def test_intelligent_orientation_flips_top_heavy_t_shape() -> None:
    # T-Form mit breiter Kappe oben (großer Überhang) und schmalem Fuß unten
    stem = trimesh.creation.box(extents=[12.0, 12.0, 25.0])
    stem.apply_translation([0.0, 0.0, 12.5])
    cap = trimesh.creation.box(extents=[60.0, 60.0, 8.0])
    cap.apply_translation([0.0, 0.0, 29.0])
    t_shape = trimesh.util.concatenate([stem, cap])

    oriented, ev = evaluate_and_select_orientation(t_shape, material="ABS")
    assert ev.changed is True
    assert ev.candidates_evaluated >= 4
    assert ev.after_bed_contact_mm2 > ev.before_bed_contact_mm2
    assert ev.after_overhang_pct < ev.before_overhang_pct

    # Auch über analyze_and_repair_mesh sauber auf Z = 0 geerdet
    res = analyze_and_repair_mesh(t_shape, auto_orient=True, material="ABS")
    assert res.auto_oriented is True
    assert res.dfam.orientation is not None
    assert res.dfam.orientation.changed is True
    assert pytest.approx(res.after.bounds_min_mm[2], abs=1e-4) == 0.0


def test_sharp_concave_stress_riser_and_adaptive_reinforcement() -> None:
    bracket = _make_l_bracket_numpy()
    res = analyze_and_repair_mesh(
        bracket,
        material="ABS",
        quality="industrial",
        dfam_config=DfamConfig(structural_reinforcement=True),
    )

    s = res.dfam.structural
    assert s.sharp_concave_edge_count >= 1
    assert s.sharp_concave_edge_length_mm >= 20.0
    assert s.stress_concentration_risk is True
    assert any("Kerbspannungsreduktion" in rec for rec in s.structural_recommendations_de)

    # Adaptive 3MF-Strukturverstärkungen müssen aktiv sein
    assert res.dfam.slicer_reinforcements.get("wall_loops") == "5"
    assert res.dfam.slicer_reinforcements.get("sparse_infill_pattern") == "gyroid"


def test_warp_risk_high_for_large_abs_plate_triggers_wider_brim() -> None:
    large_plate = trimesh.creation.box(extents=[160.0, 110.0, 8.0])

    abs_res = analyze_and_repair_mesh(
        large_plate,
        material="ABS",
        quality="industrial",
        dfam_config=DfamConfig(structural_reinforcement=True),
    )
    assert abs_res.dfam.structural.warp_risk_level == "hoch"
    assert abs_res.dfam.slicer_reinforcements.get("brim_width") == "10"

    pla_diag = analyze_structural_dfam(large_plate, material="PLA")
    assert pla_diag.warp_risk_score < abs_res.dfam.structural.warp_risk_score


def test_base_flattening_snaps_uneven_bottom_safely() -> None:
    box = trimesh.creation.box(extents=[30.0, 30.0, 15.0])
    box.apply_translation([0.0, 0.0, 7.5])
    # Einen unteren Vertex minimal (+0.04 mm) anheben -> leicht unebene Basis
    min_z = float(box.bounds[0][2])
    bottom_idxs = np.where(np.isclose(box.vertices[:, 2], min_z, atol=1e-5))[0]
    box.vertices[bottom_idxs[0], 2] = min_z + 0.04

    flattened, changed, count = flatten_mesh_base(box, tolerance_mm=0.08)
    assert changed is True
    assert count == 1
    assert flattened.is_watertight is True
    assert np.allclose(flattened.vertices[bottom_idxs, 2], min_z, atol=1e-6)


def test_shrinkage_compensation_and_validation() -> None:
    box = trimesh.creation.box(extents=[100.0, 50.0, 20.0])
    scaled, changed, note = apply_shrinkage_compensation(box, xy_pct=0.5, z_pct=0.2)
    assert changed is True
    assert "+0.50 %" in note
    assert pytest.approx(scaled.extents[0], abs=1e-3) == 100.5
    assert pytest.approx(scaled.extents[1], abs=1e-3) == 50.25
    assert pytest.approx(scaled.extents[2], abs=1e-3) == 20.04

    with pytest.raises(ValueError, match="sicheren Bereich"):
        apply_shrinkage_compensation(box, xy_pct=10.0)


def test_volume_preserving_taubin_smoothing() -> None:
    sphere = trimesh.creation.icosphere(subdivisions=2, radius=15.0)
    res = analyze_and_repair_mesh(
        sphere,
        dfam_config=DfamConfig(smooth_mesh=True, smooth_iterations=2),
    )
    assert res.after.is_watertight is True
    assert any("Taubin-Smoothing" in act for act in res.dfam.geometry_actions_de)


def test_step_graceful_fallback_without_cad_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    step_file = tmp_path / "housing.step"
    step_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    monkeypatch.setattr("p2s_optimizer.cad_backend.detect_cad_backend", lambda: None)

    res = optimize_file(step_file, material="ABS", quality="industrial", output_dir=tmp_path)
    assert res.skipped is True
    assert "CAD-Backend" in res.skip_reason
    assert res.output_path is None


def test_step_pipeline_with_cad_backend_adapter(tmp_path: Path) -> None:
    step_file = tmp_path / "mount.step"
    step_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    def fake_cad_loader(path: Path, options: CadOptions) -> CadLoadResult:
        mesh = _make_l_bracket_numpy()
        return CadLoadResult(
            mesh=mesh,
            backend_used="cadquery-mock",
            cad_actions_de=[
                f"STEP-CAD-Import via Mock ({path.name})",
                f"CAD-Verrundung R={options.fillet_radius_mm:.2f} mm",
            ],
        )

    res = optimize_file(
        step_file,
        material="ABS",
        quality="industrial",
        output_dir=tmp_path,
        cad_options=CadOptions(fillet_radius_mm=1.0),
        cad_backend_override=fake_cad_loader,
    )
    assert res.skipped is False
    assert res.cad_backend_used == "cadquery-mock"
    assert len(res.cad_actions_de) == 2
    assert res.output_path is not None and res.output_path.exists()
    assert res.validation is not None and res.validation.valid is True

    md = render_markdown_report([res])
    assert "Stufe 1: CAD- & Python-Struktur-/Geometrie-Optimierung (DfAM)" in md
    assert "cadquery-mock" in md
    assert "Stufe 2: Angewendete Bambu Lab P2S Druckeinstellungen (3MF)" in md


def test_per_model_hook_blocked_by_default_and_runs_with_opt_in(tmp_path: Path) -> None:
    stl_file = tmp_path / "spacer.stl"
    trimesh.creation.box(extents=[20.0, 20.0, 10.0]).export(stl_file)

    sentinel = tmp_path / "hook_ran.txt"
    hook_file = tmp_path / "optimize.py"
    hook_file.write_text(
        f"""
from pathlib import Path
import trimesh

HOOK_DESCRIPTION = "Test-Hook: Höhe um 50 % verstärkt"

def optimize_model(mesh: trimesh.Trimesh, context) -> trimesh.Trimesh:
    Path({str(sentinel)!r}).write_text("executed", encoding="utf-8")
    mesh.apply_scale([1.0, 1.0, 1.5])
    return mesh
""",
        encoding="utf-8",
    )

    # 1. Standard (AGENTS.md Sicherheit): Hook darf NICHT ausgeführt werden
    res_safe = optimize_file(stl_file, output_dir=tmp_path / "out_safe", allow_model_hooks=False)
    assert not sentinel.exists()
    assert res_safe.hook_report is not None
    assert res_safe.hook_report.discovered is True
    assert res_safe.hook_report.executed is False
    assert res_safe.hook_report.skipped_for_security is True
    assert pytest.approx(res_safe.combined_extents_mm[2], abs=1e-3) == 10.0

    # 2. Explizites Opt-In: Hook wird ausgeführt und modifiziert Geometrie
    res_optin = optimize_file(stl_file, output_dir=tmp_path / "out_optin", allow_model_hooks=True)
    assert sentinel.exists()
    assert res_optin.hook_report is not None
    assert res_optin.hook_report.executed is True
    assert "verstärkt" in res_optin.hook_report.summary_de
    assert pytest.approx(res_optin.combined_extents_mm[2], abs=1e-3) == 15.0
    assert res_optin.validation is not None and res_optin.validation.valid is True


def test_hook_discovery_rejects_symlink_outside_model_dir(tmp_path: Path) -> None:
    outside = tmp_path / "outside_hook.py"
    outside.write_text("def optimize_model(m, c): return m\n", encoding="utf-8")

    model_dir = tmp_path / "model"
    model_dir.mkdir()
    stl_file = model_dir / "part.stl"
    trimesh.creation.box(extents=[10.0, 10.0, 10.0]).export(stl_file)
    (model_dir / "optimize.py").symlink_to(outside)

    assert discover_model_hook(stl_file) is None


def test_cli_dfam_options_end_to_end(tmp_path: Path) -> None:
    stl_file = tmp_path / "bracket.stl"
    _make_l_bracket_numpy().export(stl_file)

    report_md = tmp_path / "dfam_report.md"
    report_json = tmp_path / "dfam_report.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(CLI_SCRIPT),
            str(stl_file),
            "--material",
            "ABS",
            "--quality",
            "industrial",
            "--auto-orient",
            "--shrinkage-xy",
            "0.5",
            "--hole-compensation",
            "0.1",
            "--output-dir",
            str(tmp_path),
            "--report",
            str(report_md),
            "--json-report",
            str(report_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"

    md_text = report_md.read_text(encoding="utf-8")
    assert "Stufe 1: CAD- & Python-Struktur-/Geometrie-Optimierung (DfAM)" in md_text
    assert "Stufe 2: Angewendete Bambu Lab P2S Druckeinstellungen (3MF)" in md_text
    assert "Kerbspannungsrisiko" in md_text
    assert "Warping-Risiko" in md_text

    parsed = json.loads(report_json.read_text(encoding="utf-8"))
    assert parsed[0]["validation"]["valid"] is True
    assert parsed[0]["slicer_reinforcements"].get("xy_hole_compensation") == "0.1"
    assert parsed[0]["slicer_reinforcements"].get("wall_loops") == "5"
    assert parsed[0]["slicer_reinforcements"].get("sparse_infill_pattern") == "gyroid"

    out_3mf = Path(parsed[0]["output_path"])
    reloaded = load_model(out_3mf)
    assert reloaded.parts[0].mesh.is_watertight is True
