"""Geometrie-Analyse, Mesh-Reparatur und Druckbarkeitsprüfung für den Bambu Lab P2S."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from .dfam_optimizer import (
    DfamConfig,
    DfamOptimizationSummary,
    analyze_structural_dfam,
    apply_shrinkage_compensation,
    apply_volume_preserving_smoothing,
    compute_overhang_and_contact,
    compute_structural_slicer_reinforcements,
    evaluate_and_select_orientation,
    flatten_mesh_base,
)
from .profiles import P2S_BED_CENTER_XY, P2S_BUILD_VOLUME_MM

OVERHANG_ANGLE_THRESHOLD_DEG = 45.0
THIN_WALL_THRESHOLD_MM = 0.80  # 2 × 0,40 mm Außenwandbreite
BED_CONTACT_Z_TOLERANCE_MM = 0.25


@dataclass
class MeshStats:
    vertices: int
    faces: int
    is_watertight: bool
    is_winding_consistent: bool
    is_volume: bool
    body_count: int
    extents_mm: tuple[float, float, float]
    bounds_min_mm: tuple[float, float, float]
    bounds_max_mm: tuple[float, float, float]
    volume_cm3: float
    area_cm2: float


@dataclass
class PrintabilityDiagnostics:
    fits_build_volume: bool
    fits_with_brim: bool
    brim_width_mm: float
    build_volume_mm: tuple[float, float, float]
    overflow_axes: list[str] = field(default_factory=list)
    overhang_area_pct: float = 0.0
    overhang_face_count: int = 0
    support_recommended: bool = False
    bed_contact_area_mm2: float = 0.0
    estimated_min_thickness_mm: float | None = None
    thin_wall_risk: bool = False
    thin_wall_sample_pct: float = 0.0
    warnings_de: list[str] = field(default_factory=list)


@dataclass
class MeshAnalysisResult:
    mesh: trimesh.Trimesh
    before: MeshStats
    after: MeshStats
    repairs_applied: list[str]
    auto_oriented: bool
    grounding_shift_mm: tuple[float, float, float]
    diagnostics: PrintabilityDiagnostics
    duplicate_faces_removed: int = 0
    degenerate_faces_removed: int = 0
    holes_filled: bool = False
    normals_fixed: bool = False
    dfam: DfamOptimizationSummary = field(default_factory=DfamOptimizationSummary)


def _collect_stats(mesh: trimesh.Trimesh) -> MeshStats:
    bounds = mesh.bounds
    extents = mesh.extents
    volume_mm3 = float(abs(mesh.volume)) if len(mesh.faces) > 0 else 0.0
    area_mm2 = float(mesh.area) if len(mesh.faces) > 0 else 0.0
    return MeshStats(
        vertices=int(len(mesh.vertices)),
        faces=int(len(mesh.faces)),
        is_watertight=bool(mesh.is_watertight),
        is_winding_consistent=bool(mesh.is_winding_consistent),
        is_volume=bool(mesh.is_volume),
        body_count=int(mesh.body_count) if len(mesh.faces) > 0 else 0,
        extents_mm=(float(extents[0]), float(extents[1]), float(extents[2])),
        bounds_min_mm=(float(bounds[0][0]), float(bounds[0][1]), float(bounds[0][2])),
        bounds_max_mm=(float(bounds[1][0]), float(bounds[1][1]), float(bounds[1][2])),
        volume_cm3=volume_mm3 / 1000.0,
        area_cm2=area_mm2 / 100.0,
    )


def _compute_overhang_metrics(
    mesh: trimesh.Trimesh,
    threshold_deg: float = OVERHANG_ANGLE_THRESHOLD_DEG,
) -> tuple[float, int, float]:
    """Berechnet Überhangfläche (%), Anzahl überhängender Dreiecke und Bettkontaktfläche (mm²)."""
    oh_pct, oh_faces, _, _, bed_contact_area = compute_overhang_and_contact(
        mesh,
        threshold_deg=threshold_deg,
    )
    return oh_pct, oh_faces, bed_contact_area


def _estimate_thin_walls(
    mesh: trimesh.Trimesh,
    threshold_mm: float = THIN_WALL_THRESHOLD_MM,
    sample_count: int = 400,
) -> tuple[float | None, bool, float]:
    """Schätzt lokale Wandstärken deterministisch über gegenüberliegende Oberflächenpunkte.

    Nutzt `cKDTree` auf flächengewichteten Stichprobenpunkten, um für Punkte mit
    entgegengesetzter Normale (dot < -0.7) den kürzesten Abstand entlang der
    Gegenrichtung zu bestimmen.
    """
    if len(mesh.faces) == 0 or float(mesh.area) <= 0.0:
        return None, False, 0.0

    n_samples = min(sample_count, max(64, len(mesh.faces) * 2))
    rng = np.random.default_rng(42)

    # Deterministische flächengewichtete Stichprobe
    areas = mesh.area_faces
    probs = areas / np.sum(areas)
    face_indices = rng.choice(len(mesh.faces), size=n_samples, p=probs)
    u = rng.random(n_samples)
    v = rng.random(n_samples)
    swap = u + v > 1.0
    u[swap] = 1.0 - u[swap]
    v[swap] = 1.0 - v[swap]
    w = 1.0 - u - v

    tris = mesh.vertices[mesh.faces[face_indices]]
    points = (
        tris[:, 0, :] * w[:, None]
        + tris[:, 1, :] * u[:, None]
        + tris[:, 2, :] * v[:, None]
    )
    normals = mesh.face_normals[face_indices]

    tree = cKDTree(points)
    k = min(24, n_samples)
    dists, idxs = tree.query(points, k=k)

    thicknesses: list[float] = []
    for i in range(n_samples):
        n_i = normals[i]
        p_i = points[i]
        best_d: float | None = None
        for d, j in zip(dists[i][1:], idxs[i][1:]):
            if d <= 1e-4:
                continue
            # Gegenüberliegende Wand: Normale zeigt entgegengesetzt und Punkt liegt "hinter" p_i
            if float(np.dot(n_i, normals[j])) < -0.7:
                vec = points[j] - p_i
                proj = float(np.dot(vec, -n_i))
                if proj > 0.05 and proj >= 0.6 * float(d):
                    best_d = float(d)
                    break
        if best_d is not None:
            thicknesses.append(best_d)

    if not thicknesses:
        min_extent = float(np.min(mesh.extents))
        return min_extent, min_extent < threshold_mm, 0.0

    arr = np.array(thicknesses, dtype=float)
    p5_thickness = float(np.percentile(arr, 5))
    thin_pct = float(np.mean(arr < threshold_mm) * 100.0)
    thin_risk = p5_thickness < threshold_mm and thin_pct >= 5.0
    return p5_thickness, thin_risk, thin_pct


def _auto_orient_lay_flat(
    mesh: trimesh.Trimesh,
    *,
    material: str = "ABS",
) -> tuple[trimesh.Trimesh, bool]:
    """Sucht eine stabile Liegeposition mit maximaler Auflagefläche und minimalen Überhängen."""
    oriented, evaluation = evaluate_and_select_orientation(mesh, material=material)
    return oriented, evaluation.changed


def analyze_and_repair_mesh(
    mesh: trimesh.Trimesh,
    *,
    auto_orient: bool = False,
    brim_width_mm: float = 8.0,
    center_on_bed: bool = True,
    material: str = "ABS",
    quality: str = "industrial",
    dfam_config: DfamConfig | None = None,
) -> MeshAnalysisResult:
    """Analysiert, repariert, optimiert (DfAM) und positioniert ein 3D-Mesh für den Bambu Lab P2S."""
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError("Ungültiges oder leeres 3D-Mesh.")

    cfg = dfam_config or DfamConfig(auto_orient=auto_orient)
    effective_auto_orient = bool(auto_orient or cfg.auto_orient)

    work = mesh.copy()
    before = _collect_stats(work)
    repairs: list[str] = []
    dfam_actions: list[str] = []

    # 1. Nicht-finite Werte entfernen
    work.remove_infinite_values()

    # 2. Doppelte Vertices zusammenführen
    verts_before = len(work.vertices)
    work.merge_vertices()
    if len(work.vertices) < verts_before:
        repairs.append(
            f"Doppelte Vertices verschmolzen ({verts_before} → {len(work.vertices)})"
        )

    # 3. Doppelte Dreiecke entfernen
    faces_before_dup = len(work.faces)
    unique_mask = work.unique_faces()
    duplicate_faces_removed = int(faces_before_dup - int(np.sum(unique_mask)))
    if duplicate_faces_removed > 0:
        work.update_faces(unique_mask)
        repairs.append(f"{duplicate_faces_removed} doppelte Dreiecke entfernt")

    # 4. Degenerierte Dreiecke (Fläche ≈ 0) entfernen
    faces_before_deg = len(work.faces)
    nondeg_mask = work.nondegenerate_faces()
    degenerate_faces_removed = int(faces_before_deg - int(np.sum(nondeg_mask)))
    if degenerate_faces_removed > 0:
        work.update_faces(nondeg_mask)
        repairs.append(f"{degenerate_faces_removed} degenerierte Dreiecke entfernt")

    work.remove_unreferenced_vertices()

    # 5. Löcher schließen, falls nicht wasserdicht
    holes_filled = False
    if not work.is_watertight:
        trimesh.repair.fill_holes(work)
        if work.is_watertight:
            holes_filled = True
            repairs.append("Offene Mesh-Löcher geschlossen (jetzt wasserdicht/manifold)")
        else:
            repairs.append("Lochreparatur versucht (Mesh bleibt teilweise offen)")

    # 6. Normalen- und Winding-Konsistenz reparieren
    normals_fixed = False
    if not work.is_winding_consistent or (work.is_watertight and work.volume < 0):
        trimesh.repair.fix_normals(work, multibody=True)
        normals_fixed = True
        repairs.append("Flächennormalen und Winding-Reihenfolge korrigiert")

    # 7. Optionale geometrische DfAM-Optimierungen:
    #    a) Schrumpfungskompensation (XY/Z)
    if abs(cfg.shrinkage_compensation_xy_pct) > 1e-5 or abs(cfg.shrinkage_compensation_z_pct) > 1e-5:
        work, scaled, scale_note = apply_shrinkage_compensation(
            work,
            xy_pct=cfg.shrinkage_compensation_xy_pct,
            z_pct=cfg.shrinkage_compensation_z_pct,
        )
        if scaled and scale_note:
            dfam_actions.append(scale_note)
            repairs.append(scale_note)

    #    b) Optionales volumen-erhaltendes Taubin-Smoothing
    if cfg.smooth_mesh:
        work, smoothed, smooth_note = apply_volume_preserving_smoothing(
            work,
            iterations=cfg.smooth_iterations,
        )
        if smoothed and smooth_note:
            dfam_actions.append(smooth_note)
            repairs.append(smooth_note)

    #    c) Intelligente Druckorientierung (planare Basisflächen + konvexe Hülle + Kardinalachsen)
    auto_oriented = False
    orientation_eval = None
    if effective_auto_orient:
        work, orientation_eval = evaluate_and_select_orientation(work, material=material)
        auto_oriented = orientation_eval.changed
        if auto_oriented:
            dfam_actions.append(orientation_eval.reason_de)
            repairs.append(orientation_eval.reason_de)

    #    d) Sichere Basis-Planarisierung vor Z=0-Erdung
    if cfg.flatten_base:
        work, flattened, flat_count = flatten_mesh_base(
            work,
            tolerance_mm=cfg.base_flatten_tolerance_mm,
        )
        if flattened:
            note = (
                f"Basisfläche planarisiert ({flat_count} leicht unebene Basis-Vertices "
                f"innerhalb {cfg.base_flatten_tolerance_mm:.2f} mm sauber auf Z = 0,00 mm ausgerichtet)"
            )
            dfam_actions.append(note)
            repairs.append(note)

    # 8. Auf Druckbett zentrieren (X=128, Y=128) und auf Z=0 erden
    bounds = work.bounds
    cx = float((bounds[0][0] + bounds[1][0]) / 2.0)
    cy = float((bounds[0][1] + bounds[1][1]) / 2.0)
    min_z = float(bounds[0][2])

    if center_on_bed:
        dx = P2S_BED_CENTER_XY[0] - cx
        dy = P2S_BED_CENTER_XY[1] - cy
    else:
        dx = 0.0
        dy = 0.0
    dz = -min_z

    if abs(dx) > 1e-4 or abs(dy) > 1e-4 or abs(dz) > 1e-4:
        work.apply_translation([dx, dy, dz])
        if abs(dz) > 1e-4:
            repairs.append(f"Auf Z = 0,00 mm geerdet (Verschiebung Z: {dz:+.2f} mm)")
        if center_on_bed and (abs(dx) > 1e-4 or abs(dy) > 1e-4):
            repairs.append(
                f"Auf P2S-Druckbett zentriert (128 × 128 mm; ΔX={dx:+.2f} mm, ΔY={dy:+.2f} mm)"
            )

    after = _collect_stats(work)

    # 9. Druckbarkeits- & DfAM-Strukturdiagnose
    ext = after.extents_mm
    overflow_axes: list[str] = []
    for axis_name, size, limit in zip(("X", "Y", "Z"), ext, P2S_BUILD_VOLUME_MM):
        if size > limit + 1e-3:
            overflow_axes.append(f"{axis_name} ({size:.2f} mm > {limit:.0f} mm)")

    fits_build_volume = len(overflow_axes) == 0
    fits_with_brim = (
        ext[0] + 2.0 * brim_width_mm <= P2S_BUILD_VOLUME_MM[0] + 1e-3
        and ext[1] + 2.0 * brim_width_mm <= P2S_BUILD_VOLUME_MM[1] + 1e-3
        and ext[2] <= P2S_BUILD_VOLUME_MM[2] + 1e-3
    )
    fits_with_wider_brim = (
        ext[0] + 20.0 <= P2S_BUILD_VOLUME_MM[0] + 1e-3
        and ext[1] + 20.0 <= P2S_BUILD_VOLUME_MM[1] + 1e-3
        and ext[2] <= P2S_BUILD_VOLUME_MM[2] + 1e-3
    )

    overhang_pct, overhang_faces, bed_contact_area = _compute_overhang_metrics(work)
    support_recommended = overhang_pct >= 1.0

    min_thickness, thin_wall_risk, thin_wall_pct = _estimate_thin_walls(work)

    structural = analyze_structural_dfam(
        work,
        material=material,
        thin_wall_risk=thin_wall_risk,
        overhang_area_pct=overhang_pct,
        bed_contact_area_mm2=bed_contact_area,
    )

    slicer_reinforcements: dict[str, Any] = {}
    slicer_reinforcement_reasons: list[str] = []
    if cfg.structural_reinforcement:
        slicer_reinforcements, slicer_reinforcement_reasons = compute_structural_slicer_reinforcements(
            structural,
            material=material,
            quality=quality,
            thin_wall_risk=thin_wall_risk,
            fits_with_wider_brim=fits_with_wider_brim,
            xy_hole_compensation_mm=cfg.xy_hole_compensation_mm,
        )

    dfam_summary = DfamOptimizationSummary(
        orientation=orientation_eval,
        structural=structural,
        geometry_actions_de=dfam_actions,
        slicer_reinforcements=slicer_reinforcements,
        slicer_reinforcement_reasons_de=slicer_reinforcement_reasons,
    )

    warnings_de: list[str] = []
    if not after.is_watertight:
        warnings_de.append(
            "Mesh ist nach automatischer Reparatur nicht vollständig wasserdicht – "
            "bitte im Slicer (Bambu Studio) die Netzreparatur prüfen."
        )
    if not fits_build_volume:
        warnings_de.append(
            f"Modell überschreitet den P2S-Bauraum (256 × 256 × 256 mm): {', '.join(overflow_axes)}."
        )
    elif not fits_with_brim:
        warnings_de.append(
            f"Modell passt in den Bauraum, aber mit {brim_width_mm:.0f} mm Brim wird "
            "die nutzbare X/Y-Fläche von 256 × 256 mm überschritten."
        )
    if support_recommended:
        warnings_de.append(
            f"Überhänge > {OVERHANG_ANGLE_THRESHOLD_DEG:.0f}° erkannt ({overhang_pct:.1f} % der Oberfläche) – "
            "Stützstrukturen (`normal(auto)`, nur vom Druckbett) aktiviert."
        )
    if thin_wall_risk and min_thickness is not None:
        warnings_de.append(
            f"Dünnwand-Hinweis: geschätzte minimale Wandstärke ca. {min_thickness:.2f} mm "
            f"(< {THIN_WALL_THRESHOLD_MM:.2f} mm für 2 Außenwände mit 0,4 mm Düse; "
            "Arachne-Wandgenerator ist aktiv)."
        )
    if after.body_count > 1:
        warnings_de.append(
            f"Mesh besteht aus {after.body_count} getrennten Teilkörpern – "
            "Auflage und Ausrichtung im Slicer kontrollieren."
        )

    diagnostics = PrintabilityDiagnostics(
        fits_build_volume=fits_build_volume,
        fits_with_brim=fits_with_brim,
        brim_width_mm=brim_width_mm,
        build_volume_mm=P2S_BUILD_VOLUME_MM,
        overflow_axes=overflow_axes,
        overhang_area_pct=overhang_pct,
        overhang_face_count=overhang_faces,
        support_recommended=support_recommended,
        bed_contact_area_mm2=bed_contact_area,
        estimated_min_thickness_mm=min_thickness,
        thin_wall_risk=thin_wall_risk,
        thin_wall_sample_pct=thin_wall_pct,
        warnings_de=warnings_de,
    )

    return MeshAnalysisResult(
        mesh=work,
        before=before,
        after=after,
        repairs_applied=repairs,
        auto_oriented=auto_oriented,
        grounding_shift_mm=(dx, dy, dz),
        diagnostics=diagnostics,
        duplicate_faces_removed=duplicate_faces_removed,
        degenerate_faces_removed=degenerate_faces_removed,
        holes_filled=holes_filled,
        normals_fixed=normals_fixed,
        dfam=dfam_summary,
    )


def summarize_mesh_analysis_dict(result: MeshAnalysisResult) -> dict[str, Any]:
    """Serialisiert Analyse- und Diagnosedaten in ein JSON-fähiges Dictionary."""
    return {
        "before": {
            "vertices": result.before.vertices,
            "faces": result.before.faces,
            "is_watertight": result.before.is_watertight,
            "is_winding_consistent": result.before.is_winding_consistent,
            "body_count": result.before.body_count,
            "extents_mm": [round(x, 3) for x in result.before.extents_mm],
            "volume_cm3": round(result.before.volume_cm3, 3),
        },
        "after": {
            "vertices": result.after.vertices,
            "faces": result.after.faces,
            "is_watertight": result.after.is_watertight,
            "is_winding_consistent": result.after.is_winding_consistent,
            "body_count": result.after.body_count,
            "extents_mm": [round(x, 3) for x in result.after.extents_mm],
            "bounds_min_mm": [round(x, 3) for x in result.after.bounds_min_mm],
            "bounds_max_mm": [round(x, 3) for x in result.after.bounds_max_mm],
            "volume_cm3": round(result.after.volume_cm3, 3),
            "area_cm2": round(result.after.area_cm2, 3),
        },
        "repairs_applied": result.repairs_applied,
        "auto_oriented": result.auto_oriented,
        "diagnostics": {
            "fits_build_volume": result.diagnostics.fits_build_volume,
            "fits_with_brim": result.diagnostics.fits_with_brim,
            "overflow_axes": result.diagnostics.overflow_axes,
            "overhang_area_pct": round(result.diagnostics.overhang_area_pct, 2),
            "overhang_face_count": result.diagnostics.overhang_face_count,
            "support_recommended": result.diagnostics.support_recommended,
            "bed_contact_area_mm2": round(result.diagnostics.bed_contact_area_mm2, 2),
            "estimated_min_thickness_mm": (
                round(result.diagnostics.estimated_min_thickness_mm, 3)
                if result.diagnostics.estimated_min_thickness_mm is not None
                else None
            ),
            "thin_wall_risk": result.diagnostics.thin_wall_risk,
            "warnings_de": result.diagnostics.warnings_de,
        },
        "dfam": {
            "orientation": (
                {
                    "changed": result.dfam.orientation.changed,
                    "candidates_evaluated": result.dfam.orientation.candidates_evaluated,
                    "selected_source": result.dfam.orientation.selected_source,
                    "before_bed_contact_mm2": round(result.dfam.orientation.before_bed_contact_mm2, 2),
                    "after_bed_contact_mm2": round(result.dfam.orientation.after_bed_contact_mm2, 2),
                    "before_overhang_pct": round(result.dfam.orientation.before_overhang_pct, 2),
                    "after_overhang_pct": round(result.dfam.orientation.after_overhang_pct, 2),
                    "reason_de": result.dfam.orientation.reason_de,
                }
                if result.dfam.orientation is not None
                else None
            ),
            "structural": {
                "steep_overhang_area_pct": round(result.dfam.structural.steep_overhang_area_pct, 2),
                "steep_overhang_face_count": result.dfam.structural.steep_overhang_face_count,
                "sharp_concave_edge_count": result.dfam.structural.sharp_concave_edge_count,
                "sharp_concave_edge_length_mm": round(result.dfam.structural.sharp_concave_edge_length_mm, 2),
                "stress_concentration_risk": result.dfam.structural.stress_concentration_risk,
                "warp_risk_level": result.dfam.structural.warp_risk_level,
                "warp_risk_score": result.dfam.structural.warp_risk_score,
                "warp_risk_reason_de": result.dfam.structural.warp_risk_reason_de,
                "structural_recommendations_de": result.dfam.structural.structural_recommendations_de,
            },
            "geometry_actions_de": result.dfam.geometry_actions_de,
            "slicer_reinforcements": result.dfam.slicer_reinforcements,
            "slicer_reinforcement_reasons_de": result.dfam.slicer_reinforcement_reasons_de,
        },
    }
