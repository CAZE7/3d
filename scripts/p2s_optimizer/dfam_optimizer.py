"""Automatisierte DfAM-Geometrie- und Strukturoptimierung (Design for Additive Manufacturing).

Bewertet und optimiert 3D-Bauteile vom geometrischen und strukturellen Aufbau her
für den Bambu Lab P2S (0,4 mm Düse, 256 × 256 × 256 mm Bauraum):

1. Intelligente Druckorientierung (planare Basisflächen, konvexe Hülle, Kardinalachsen)
2. Strukturanalyse (steile Überhänge > 60°, scharfe konkave Kerb-/Spannungsübergänge,
   Warping-Risiko bei großen ebenen Grundflächen, Dünnwände)
3. Verifizierbare Geometrie-Optimierungen (Basis-Planarisierung auf Z = 0,
   optionales volumen-erhaltendes Taubin-Smoothing, optionale XY/Z-Schrumpfungskompensation)
4. Adaptive 3MF-Strukturverstärkungen (Wandlinien, Infill-Muster, Brim, Naht, Bohrungskompensation)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import trimesh

from .profiles import P2S_BUILD_VOLUME_MM

OVERHANG_THRESHOLD_DEG = 45.0
STEEP_OVERHANG_THRESHOLD_DEG = 60.0
BED_CONTACT_Z_TOLERANCE_MM = 0.25
SHARP_CONCAVE_ANGLE_DEG = 75.0
MIN_CONCAVE_EDGE_LENGTH_MM = 0.50


@dataclass(frozen=True)
class DfamConfig:
    """Konfiguration für die Python-Geometrie- und DfAM-Strukturoptimierung."""

    auto_orient: bool = False
    flatten_base: bool = True
    base_flatten_tolerance_mm: float = 0.08
    smooth_mesh: bool = False
    smooth_iterations: int = 3
    shrinkage_compensation_xy_pct: float = 0.0
    shrinkage_compensation_z_pct: float = 0.0
    xy_hole_compensation_mm: float = 0.0
    structural_reinforcement: bool = True


@dataclass
class OrientationCandidate:
    source: str
    bed_contact_area_mm2: float
    overhang_area_pct: float
    steep_overhang_area_pct: float
    height_mm: float
    warp_risk_score: float
    score: float


@dataclass
class OrientationEvaluation:
    changed: bool
    candidates_evaluated: int
    selected_source: str
    before_bed_contact_mm2: float
    after_bed_contact_mm2: float
    before_overhang_pct: float
    after_overhang_pct: float
    reason_de: str
    candidates: list[OrientationCandidate] = field(default_factory=list)


@dataclass
class StructuralDiagnostics:
    steep_overhang_area_pct: float = 0.0
    steep_overhang_face_count: int = 0
    sharp_concave_edge_count: int = 0
    sharp_concave_edge_length_mm: float = 0.0
    stress_concentration_risk: bool = False
    warp_risk_level: str = "niedrig"  # niedrig | mittel | hoch
    warp_risk_score: float = 0.0
    warp_risk_reason_de: str = ""
    structural_recommendations_de: list[str] = field(default_factory=list)


@dataclass
class DfamOptimizationSummary:
    orientation: OrientationEvaluation | None = None
    structural: StructuralDiagnostics = field(default_factory=StructuralDiagnostics)
    geometry_actions_de: list[str] = field(default_factory=list)
    slicer_reinforcements: dict[str, Any] = field(default_factory=dict)
    slicer_reinforcement_reasons_de: list[str] = field(default_factory=list)


def compute_overhang_and_contact(
    mesh: trimesh.Trimesh,
    threshold_deg: float = OVERHANG_THRESHOLD_DEG,
    steep_threshold_deg: float = STEEP_OVERHANG_THRESHOLD_DEG,
) -> tuple[float, int, float, int, float]:
    """Berechnet Überhang (>45°), steilen Überhang (>60°) und Druckbettkontakt (mm²)."""
    if len(mesh.faces) == 0:
        return 0.0, 0, 0.0, 0, 0.0

    normals = mesh.face_normals
    areas = mesh.area_faces
    total_area = float(np.sum(areas))
    if total_area <= 0.0:
        return 0.0, 0, 0.0, 0, 0.0

    min_z = float(mesh.bounds[0][2])
    face_z_max = mesh.vertices[mesh.faces][:, :, 2].max(axis=1)
    on_bed_mask = (face_z_max <= min_z + BED_CONTACT_Z_TOLERANCE_MM) & (normals[:, 2] < -0.85)
    bed_contact_area = float(np.sum(areas[on_bed_mask]))

    nz_threshold = -float(np.sin(np.deg2rad(threshold_deg)))
    overhang_mask = (normals[:, 2] < nz_threshold) & (~on_bed_mask)
    overhang_area = float(np.sum(areas[overhang_mask]))
    overhang_pct = (overhang_area / total_area) * 100.0

    steep_nz_threshold = -float(np.sin(np.deg2rad(steep_threshold_deg)))
    steep_mask = (normals[:, 2] < steep_nz_threshold) & (~on_bed_mask)
    steep_area = float(np.sum(areas[steep_mask]))
    steep_pct = (steep_area / total_area) * 100.0

    return (
        overhang_pct,
        int(np.sum(overhang_mask)),
        steep_pct,
        int(np.sum(steep_mask)),
        bed_contact_area,
    )


def _rotation_to_align_normal_to_neg_z(normal: np.ndarray) -> np.ndarray:
    """Berechnet eine 4x4-Rotationsmatrix, die `normal` auf `(0, 0, -1)` ausrichtet."""
    n = np.asarray(normal, dtype=float)
    norm = float(np.linalg.norm(n))
    if norm < 1e-8:
        return np.eye(4, dtype=float)
    n = n / norm
    target = np.array([0.0, 0.0, -1.0], dtype=float)
    dot = float(np.clip(np.dot(n, target), -1.0, 1.0))
    if dot > 0.999999:
        return np.eye(4, dtype=float)
    if dot < -0.999999:
        return trimesh.transformations.rotation_matrix(np.pi, [1.0, 0.0, 0.0])
    axis = np.cross(n, target)
    axis_norm = float(np.linalg.norm(axis))
    if axis_norm < 1e-8:
        return np.eye(4, dtype=float)
    angle = float(np.arccos(dot))
    return trimesh.transformations.rotation_matrix(angle, axis / axis_norm)


def _estimate_warp_risk(
    mesh: trimesh.Trimesh,
    bed_contact_area_mm2: float,
    material: str = "ABS",
) -> tuple[str, float, str]:
    """Bewertet das Warping-Risiko anhand Grundfläche, Kantenlänge, Seitenverhältnis und Material."""
    ext = mesh.extents
    max_xy = float(max(ext[0], ext[1]))
    min_xy = float(max(min(ext[0], ext[1]), 1e-3))
    aspect_xy = max_xy / min_xy
    mat = material.upper()
    high_shrink_mat = mat in {"ABS", "ASA"}

    score = 0.0
    reasons: list[str] = []

    if max_xy >= 120.0:
        score += 2.0
        reasons.append(f"große XY-Spannweite ({max_xy:.0f} mm)")
    elif max_xy >= 70.0:
        score += 1.0
        reasons.append(f"mittlere XY-Spannweite ({max_xy:.0f} mm)")

    if bed_contact_area_mm2 >= 4000.0:
        score += 2.0
        reasons.append(f"große ebene Grundfläche ({bed_contact_area_mm2 / 100.0:.1f} cm²)")
    elif bed_contact_area_mm2 >= 1500.0:
        score += 1.0

    if aspect_xy >= 3.0 and max_xy >= 60.0:
        score += 1.0
        reasons.append(f"langgestreckte Geometrie (Verhältnis {aspect_xy:.1f}:1)")

    if high_shrink_mat:
        score *= 1.35
    else:
        score *= 0.6

    if score >= 3.5:
        level = "hoch"
    elif score >= 1.5:
        level = "mittel"
    else:
        level = "niedrig"

    if not reasons:
        reason_text = f"Kompakte Grundfläche ({max_xy:.0f} mm, Material {mat})"
    else:
        reason_text = f"{', '.join(reasons)} bei Material {mat}"

    return level, round(score, 2), reason_text


def _extract_planar_base_candidates(mesh: trimesh.Trimesh, max_clusters: int = 6) -> list[np.ndarray]:
    """Findet die größten planaren Flächencluster des Meshes als Orientierungskandidaten."""
    if len(mesh.faces) == 0:
        return []

    normals = mesh.face_normals
    areas = mesh.area_faces

    # Normalen auf ~2°-Raster quantisieren, um koplanare Flächen zu gruppieren
    quantized = np.round(normals * 25.0).astype(int)
    cluster_areas: dict[tuple[int, int, int], float] = {}
    cluster_weighted_normals: dict[tuple[int, int, int], np.ndarray] = {}

    for q, n, a in zip(quantized, normals, areas):
        if a <= 1e-6:
            continue
        key = (int(q[0]), int(q[1]), int(q[2]))
        cluster_areas[key] = cluster_areas.get(key, 0.0) + float(a)
        if key not in cluster_weighted_normals:
            cluster_weighted_normals[key] = n * float(a)
        else:
            cluster_weighted_normals[key] += n * float(a)

    ranked = sorted(cluster_areas.items(), key=lambda kv: kv[1], reverse=True)[:max_clusters]
    transforms: list[np.ndarray] = []
    for key, _ in ranked:
        mean_n = cluster_weighted_normals[key]
        transforms.append(_rotation_to_align_normal_to_neg_z(mean_n))
    return transforms


def evaluate_and_select_orientation(
    mesh: trimesh.Trimesh,
    *,
    material: str = "ABS",
    build_volume_mm: tuple[float, float, float] = P2S_BUILD_VOLUME_MM,
) -> tuple[trimesh.Trimesh, OrientationEvaluation]:
    """Bewertet Orientierungskandidaten (planare Flächen, konvexe Hülle, Kardinalachsen).

    Maximiert die Druckbett-Auflagefläche, minimiert ungestützte Überhänge (>45° und >60°),
    begrenzt die Z-Bauhöhe und berücksichtigt das Warping-Risiko.
    """
    raw_candidates: list[tuple[str, np.ndarray]] = [("original", np.eye(4, dtype=float))]

    # 1. Planare Basisflächen des Meshes
    for tf in _extract_planar_base_candidates(mesh, max_clusters=6):
        raw_candidates.append(("planar_face", tf))

    # 2. Stabile Posen der konvexen Hülle
    try:
        transforms, probs = trimesh.poses.compute_stable_poses(
            mesh,
            sigma=0.0,
            n_samples=1,
            threshold=0.01,
        )
        if len(transforms) > 0:
            order = np.argsort(probs)[::-1][:8]
            for idx in order:
                raw_candidates.append(("convex_hull", transforms[idx]))
    except Exception:
        pass

    # 3. Kardinalachsen (±X, ±Y, ±Z nach unten)
    for vec in (
        [1.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, -1.0, 0.0],
        [0.0, 0.0, 1.0],
        [0.0, 0.0, -1.0],
    ):
        raw_candidates.append(("cardinal", _rotation_to_align_normal_to_neg_z(np.array(vec))))

    # Kandidaten nach Down-Vektor im Objektkoordinatensystem deduplizieren (~2° Toleranz)
    deduped: list[tuple[str, np.ndarray]] = []
    seen_down_dirs: list[np.ndarray] = []
    neg_z = np.array([0.0, 0.0, -1.0], dtype=float)
    for source, tf in raw_candidates:
        rot = tf[:3, :3]
        down_in_obj = rot.T @ neg_z
        norm = float(np.linalg.norm(down_in_obj))
        if norm < 1e-8:
            continue
        down_in_obj = down_in_obj / norm
        if any(float(np.dot(down_in_obj, prev)) > 0.9993 for prev in seen_down_dirs):
            continue
        seen_down_dirs.append(down_in_obj)
        deduped.append((source, tf))

    def _score_mesh(cand_mesh: trimesh.Trimesh, source: str) -> OrientationCandidate:
        oh_pct, _, steep_pct, _, contact_mm2 = compute_overhang_and_contact(cand_mesh)
        height = float(cand_mesh.extents[2])
        _, warp_score, _ = _estimate_warp_risk(cand_mesh, contact_mm2, material=material)
        # Komposit-DfAM-Score:
        # + hohe Auflagefläche, - Überhänge (>45° und >60°), - Z-Höhe, - Warping-Risiko
        score = (
            contact_mm2
            - (oh_pct * 22.0)
            - (steep_pct * 30.0)
            - (height * 0.6)
            - (warp_score * 12.0)
        )
        return OrientationCandidate(
            source=source,
            bed_contact_area_mm2=contact_mm2,
            overhang_area_pct=oh_pct,
            steep_overhang_area_pct=steep_pct,
            height_mm=height,
            warp_risk_score=warp_score,
            score=score,
        )

    orig_eval = _score_mesh(mesh, "original")
    evaluated: list[OrientationCandidate] = [orig_eval]

    best_mesh = mesh
    best_eval = orig_eval
    changed = False

    for source, tf in deduped[1:]:
        cand = mesh.copy()
        cand.apply_transform(tf)
        if np.any(cand.extents > np.array(build_volume_mm) + 1e-3):
            continue
        ev = _score_mesh(cand, source)
        evaluated.append(ev)

        # Nur umorientieren bei klarer Verbesserung (Score oder deutliche Überhangreduktion)
        significant_score_gain = ev.score > best_eval.score * 1.05 + 15.0
        significant_overhang_drop = (
            (best_eval.overhang_area_pct - ev.overhang_area_pct) >= 5.0
            and ev.bed_contact_area_mm2 >= best_eval.bed_contact_area_mm2 * 0.6
        )
        if significant_score_gain or significant_overhang_drop:
            best_mesh = cand
            best_eval = ev
            changed = True

    if changed:
        reason = (
            f"Optimierte Orientierung ({best_eval.source}) gewählt: "
            f"Auflagefläche {orig_eval.bed_contact_area_mm2:.1f} → {best_eval.bed_contact_area_mm2:.1f} mm², "
            f"Überhang {orig_eval.overhang_area_pct:.1f} % → {best_eval.overhang_area_pct:.1f} % "
            f"({len(evaluated)} Kandidaten geprüft)"
        )
    else:
        reason = (
            f"Ausgangsorientierung beibehalten ({len(evaluated)} Kandidaten geprüft; "
            f"Auflagefläche {orig_eval.bed_contact_area_mm2:.1f} mm², "
            f"Überhang {orig_eval.overhang_area_pct:.1f} %)"
        )

    return best_mesh, OrientationEvaluation(
        changed=changed,
        candidates_evaluated=len(evaluated),
        selected_source=best_eval.source,
        before_bed_contact_mm2=orig_eval.bed_contact_area_mm2,
        after_bed_contact_mm2=best_eval.bed_contact_area_mm2,
        before_overhang_pct=orig_eval.overhang_area_pct,
        after_overhang_pct=best_eval.overhang_area_pct,
        reason_de=reason,
        candidates=evaluated,
    )


def flatten_mesh_base(
    mesh: trimesh.Trimesh,
    tolerance_mm: float = 0.08,
) -> tuple[trimesh.Trimesh, bool, int]:
    """Planarisiert minimal unebene Basis-Vertices nahe min_z sauber auf eine Ebene.

    Prüft vorher/nachher auf gültige Dreiecke und Wasserdichtigkeit; bei Problemen
    wird die Änderung sicher verworfen.
    """
    if len(mesh.vertices) == 0 or tolerance_mm <= 0.0:
        return mesh, False, 0

    min_z = float(mesh.bounds[0][2])
    z_coords = mesh.vertices[:, 2]
    near_base = (z_coords > min_z + 1e-6) & (z_coords <= min_z + tolerance_mm)
    count = int(np.sum(near_base))
    if count == 0:
        return mesh, False, 0

    was_watertight = bool(mesh.is_watertight)
    cand = mesh.copy()
    cand.vertices[near_base, 2] = min_z

    # Sicherstellen, dass keine neuen degenerierten Dreiecke oder offene Kanten entstehen
    if not np.all(cand.nondegenerate_faces()):
        return mesh, False, 0
    if was_watertight and not cand.is_watertight:
        return mesh, False, 0

    return cand, True, count


def apply_volume_preserving_smoothing(
    mesh: trimesh.Trimesh,
    *,
    iterations: int = 3,
    max_volume_drift_pct: float = 1.5,
    max_extent_drift_mm: float = 0.5,
) -> tuple[trimesh.Trimesh, bool, str]:
    """Wendet optionales volumen-erhaltendes Taubin-Smoothing mit Maßhaltigkeitsprüfung an."""
    if iterations <= 0 or len(mesh.faces) < 12:
        return mesh, False, ""

    orig_vol = float(abs(mesh.volume)) if mesh.is_watertight else 0.0
    orig_ext = mesh.extents.copy()
    was_watertight = bool(mesh.is_watertight)

    cand = mesh.copy()
    try:
        trimesh.smoothing.filter_taubin(cand, lamb=0.5, nu=0.53, iterations=iterations)
    except Exception:
        return mesh, False, ""

    if not np.all(np.isfinite(cand.vertices)):
        return mesh, False, ""
    if was_watertight and not cand.is_watertight:
        return mesh, False, ""

    extent_drift = float(np.max(np.abs(cand.extents - orig_ext)))
    if extent_drift > max_extent_drift_mm:
        return mesh, False, ""

    if orig_vol > 1e-6:
        new_vol = float(abs(cand.volume))
        vol_drift_pct = abs(new_vol - orig_vol) / orig_vol * 100.0
        if vol_drift_pct > max_volume_drift_pct:
            return mesh, False, ""

    return (
        cand,
        True,
        f"Volumen-erhaltendes Taubin-Smoothing angewendet ({iterations} Iterationen, "
        f"max. Maßabweichung {extent_drift:.3f} mm)",
    )


def apply_shrinkage_compensation(
    mesh: trimesh.Trimesh,
    *,
    xy_pct: float = 0.0,
    z_pct: float = 0.0,
) -> tuple[trimesh.Trimesh, bool, str]:
    """Skaliert das Mesh optional zur geometrischen Schrumpfungskompensation (XY/Z in %)."""
    if abs(xy_pct) < 1e-5 and abs(z_pct) < 1e-5:
        return mesh, False, ""
    if xy_pct < -5.0 or xy_pct > 5.0 or z_pct < -5.0 or z_pct > 5.0:
        raise ValueError("Schrumpfungskompensation muss im sicheren Bereich [-5 %, +5 %] liegen.")

    sx = 1.0 + (xy_pct / 100.0)
    sy = 1.0 + (xy_pct / 100.0)
    sz = 1.0 + (z_pct / 100.0)

    cand = mesh.copy()
    center = cand.centroid
    tf = np.eye(4, dtype=float)
    tf[0, 0], tf[1, 1], tf[2, 2] = sx, sy, sz
    cand.apply_translation(-center)
    cand.apply_transform(tf)
    cand.apply_translation(center)
    return (
        cand,
        True,
        f"Geometrische Schrumpfungskompensation angewendet (XY: {xy_pct:+.2f} %, Z: {z_pct:+.2f} %)",
    )


def analyze_structural_dfam(
    mesh: trimesh.Trimesh,
    *,
    material: str = "ABS",
    thin_wall_risk: bool = False,
    overhang_area_pct: float | None = None,
    bed_contact_area_mm2: float | None = None,
) -> StructuralDiagnostics:
    """Führt eine strukturelle DfAM-Diagnose auf dem 3D-Mesh durch."""
    oh_pct, _, steep_pct, steep_faces, contact_mm2 = compute_overhang_and_contact(mesh)
    if overhang_area_pct is not None:
        oh_pct = overhang_area_pct
    if bed_contact_area_mm2 is not None:
        contact_mm2 = bed_contact_area_mm2

    # 1. Scharfe konkave Innenkanten (Kerbwirkung / Spannungskonzentrationen)
    sharp_concave_count = 0
    sharp_concave_length = 0.0
    try:
        angles = mesh.face_adjacency_angles
        convex = mesh.face_adjacency_convex
        edges = mesh.face_adjacency_edges
        if len(angles) > 0 and len(convex) == len(angles):
            angle_rad = np.deg2rad(SHARP_CONCAVE_ANGLE_DEG)
            edge_vecs = mesh.vertices[edges[:, 1]] - mesh.vertices[edges[:, 0]]
            edge_lens = np.linalg.norm(edge_vecs, axis=1)
            concave_sharp = (~convex) & (angles >= angle_rad) & (edge_lens >= MIN_CONCAVE_EDGE_LENGTH_MM)
            sharp_concave_count = int(np.sum(concave_sharp))
            sharp_concave_length = float(np.sum(edge_lens[concave_sharp]))
    except Exception:
        pass

    stress_risk = sharp_concave_count >= 1 and sharp_concave_length >= 8.0

    # 2. Warping-Risiko
    warp_level, warp_score, warp_reason = _estimate_warp_risk(mesh, contact_mm2, material=material)

    # 3. Strukturelle Handlungsempfehlungen
    recs: list[str] = []
    if stress_risk:
        recs.append(
            f"Scharfe konkave Innenübergänge erkannt ({sharp_concave_count} Kanten, "
            f"Gesamtlänge {sharp_concave_length:.1f} mm) – im CAD Verrundungen (R ≥ 1,5 mm) "
            "zur Kerbspannungsreduktion empfohlen."
        )
    if steep_pct >= 1.0:
        recs.append(
            f"Steile Überhänge > {STEEP_OVERHANG_THRESHOLD_DEG:.0f}° erkannt ({steep_pct:.1f} % der Oberfläche) – "
            "Fasen (45°), Tropfenform bei horizontalen Bohrungen oder alternative Druckausrichtung prüfen."
        )
    if warp_level == "hoch":
        recs.append(
            f"Hohes Warping-Risiko ({warp_reason}) – breiter Brim (≥ 10 mm), geschlossener Bauraum "
            "und geringe Bauteilkühlung erforderlich."
        )
    elif warp_level == "mittel":
        recs.append(
            f"Moderates Warping-Risiko ({warp_reason}) – äußerer Brim aktiv und Druckbett gut reinigen."
        )
    if thin_wall_risk:
        recs.append(
            "Dünnwand-Bereiche (< 0,80 mm) erkannt – Wandstärke im CAD nach Möglichkeit auf ≥ 1,6 mm "
            "(4 Wandlinien bei 0,4 mm Düse) verstärken."
        )

    return StructuralDiagnostics(
        steep_overhang_area_pct=steep_pct,
        steep_overhang_face_count=steep_faces,
        sharp_concave_edge_count=sharp_concave_count,
        sharp_concave_edge_length_mm=sharp_concave_length,
        stress_concentration_risk=stress_risk,
        warp_risk_level=warp_level,
        warp_risk_score=warp_score,
        warp_risk_reason_de=warp_reason,
        structural_recommendations_de=recs,
    )


def compute_structural_slicer_reinforcements(
    structural: StructuralDiagnostics,
    *,
    material: str = "ABS",
    quality: str = "industrial",
    thin_wall_risk: bool = False,
    fits_with_wider_brim: bool = True,
    xy_hole_compensation_mm: float = 0.0,
) -> tuple[dict[str, Any], list[str]]:
    """Leitet gezielte 3MF-Strukturverstärkungen aus der DfAM-Analyse ab."""
    overrides: dict[str, Any] = {}
    reasons: list[str] = []

    base_walls = 4 if quality == "industrial" else 3

    if structural.stress_concentration_risk:
        target_walls = max(base_walls + 1, 5)
        overrides["wall_loops"] = str(target_walls)
        overrides["sparse_infill_pattern"] = "gyroid"
        overrides["seam_position"] = "aligned"
        reasons.append(
            f"Strukturverstärkung wegen Kerbspannungsrisiko: {target_walls} Wandlinien + "
            "isotropes `gyroid`-Infill"
        )
    elif thin_wall_risk:
        overrides["wall_generator"] = "arachne"
        overrides["detect_thin_wall"] = "1"
        reasons.append("Dünnwand-Schutz aktiviert (`arachne` + `detect_thin_wall = 1`)")

    if structural.warp_risk_level == "hoch" and fits_with_wider_brim:
        overrides["brim_type"] = "outer_only"
        overrides["brim_width"] = "10"
        reasons.append(
            f"Anti-Warping-Verstärkung ({material}): Brim auf 10 mm erhöht"
        )

    if abs(xy_hole_compensation_mm) > 1e-5:
        overrides["xy_hole_compensation"] = f"{xy_hole_compensation_mm:.3f}".rstrip("0").rstrip(".")
        reasons.append(
            f"Bohrungs-/Passungskompensation (`xy_hole_compensation`): {xy_hole_compensation_mm:+.2f} mm"
        )

    return overrides, reasons
