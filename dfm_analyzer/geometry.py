"""Geometry analysis metrics: integrity, overhangs, orientation, wall thickness, clearance, metadata."""

from __future__ import annotations

import math
import re
from collections import defaultdict

from .models import (
    BoundingBox,
    ClearanceMetrics,
    IntegrityMetrics,
    MeshObject,
    MetadataPartCheck,
    OrientationCandidate,
    OrientationReport,
    OverhangMetrics,
    PlateSettings,
    Tri,
    Vec3,
    WallThicknessMetrics,
)

SIN_45 = math.sin(math.radians(45.0))
SIN_60 = math.sin(math.radians(60.0))
CEILING_NZ_THRESHOLD = -0.98
DEGENERATE_AREA_EPS = 1e-12

_WORD_TO_NUM = {
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "fuenf": 5,
    "sechs": 6,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "multi": 2,
}

_MULTIPART_RE = re.compile(
    r"\b("
    r"\d+|zwei|drei|vier|fünf|fuenf|sechs|two|three|four|five|six|multi"
    r")\s*[-]?\s*("
    r"teilig(?:e|en|es)?|teile|parts?|pieces?|components?"
    r")\b",
    re.IGNORECASE,
)


def compute_bounding_box(vertices: list[Vec3]) -> BoundingBox:
    if not vertices:
        return BoundingBox(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    return BoundingBox(
        min_x=round(min_x, 4),
        max_x=round(max_x, 4),
        min_y=round(min_y, 4),
        max_y=round(max_y, 4),
        min_z=round(min_z, 4),
        max_z=round(max_z, 4),
        size_x=round(max_x - min_x, 4),
        size_y=round(max_y - min_y, 4),
        size_z=round(max_z - min_z, 4),
    )


def compute_integrity(vertices: list[Vec3], triangles: list[Tri]) -> IntegrityMetrics:
    """Compute watertightness, edge topology, degenerate triangles, area, and volume."""
    undirected_counts: dict[tuple[int, int], int] = defaultdict(int)
    directed_counts: dict[tuple[int, int], int] = defaultdict(int)
    degenerate = 0
    total_area = 0.0
    signed_vol6 = 0.0

    for i0, i1, i2 in triangles:
        if i0 == i1 or i1 == i2 or i2 == i0:
            degenerate += 1
            continue
        v0, v1, v2 = vertices[i0], vertices[i1], vertices[i2]
        ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        mag = math.sqrt(nx * nx + ny * ny + nz * nz)
        if mag <= DEGENERATE_AREA_EPS:
            degenerate += 1
            continue

        total_area += 0.5 * mag
        # Signed volume * 6 = v0 . (v1 x v2)
        c0 = v1[1] * v2[2] - v1[2] * v2[1]
        c1 = v1[2] * v2[0] - v1[0] * v2[2]
        c2 = v1[0] * v2[1] - v1[1] * v2[0]
        signed_vol6 += v0[0] * c0 + v0[1] * c1 + v0[2] * c2

        for a, b in ((i0, i1), (i1, i2), (i2, i0)):
            key = (a, b) if a < b else (b, a)
            undirected_counts[key] += 1
            directed_counts[(a, b)] += 1

    boundary_edges = 0
    non_manifold_edges = 0
    inconsistent_winding = 0

    for (a, b), count in undirected_counts.items():
        if count == 1:
            boundary_edges += 1
        elif count > 2:
            non_manifold_edges += 1
        else:
            # Exactly 2 incident faces: consistent winding means (a,b) once and (b,a) once
            if directed_counts.get((a, b), 0) != 1 or directed_counts.get((b, a), 0) != 1:
                inconsistent_winding += 1

    watertight = (
        len(triangles) > 0
        and boundary_edges == 0
        and non_manifold_edges == 0
        and inconsistent_winding == 0
    )

    return IntegrityMetrics(
        vertex_count=len(vertices),
        triangle_count=len(triangles),
        watertight=watertight,
        boundary_edges=boundary_edges,
        non_manifold_edges=non_manifold_edges,
        inconsistent_winding_edges=inconsistent_winding,
        degenerate_triangles=degenerate,
        surface_area_mm2=round(total_area, 2),
        volume_mm3=round(abs(signed_vol6) / 6.0, 2),
    )


def compute_overhangs(
    vertices: list[Vec3],
    triangles: list[Tri],
    bed_contact_z_tolerance_mm: float = 0.5,
) -> OverhangMetrics:
    """Compute overhang area/percentage above 45 & 60 deg, ceilings, and bed contact."""
    if not vertices or not triangles:
        return OverhangMetrics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    min_z = min(v[2] for v in vertices)
    z_cutoff = min_z + bed_contact_z_tolerance_mm

    total_area = 0.0
    ov45 = 0.0
    ov60 = 0.0
    ceil_area = 0.0
    bed_area = 0.0

    for i0, i1, i2 in triangles:
        v0, v1, v2 = vertices[i0], vertices[i1], vertices[i2]
        ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        mag = math.sqrt(nx * nx + ny * ny + nz * nz)
        if mag <= DEGENERATE_AREA_EPS:
            continue

        area = 0.5 * mag
        total_area += area
        nzu = nz / mag

        tri_min_z = min(v0[2], v1[2], v2[2])
        tri_max_z = max(v0[2], v1[2], v2[2])

        if tri_max_z <= z_cutoff and nzu < CEILING_NZ_THRESHOLD:
            bed_area += area

        if tri_min_z <= z_cutoff:
            continue

        if nzu < -SIN_45:
            ov45 += area
        if nzu < -SIN_60:
            ov60 += area
        if nzu < CEILING_NZ_THRESHOLD:
            ceil_area += area

    denom = total_area if total_area > 0.0 else 1.0
    return OverhangMetrics(
        overhang_45_area_mm2=round(ov45, 1),
        overhang_45_pct=round(100.0 * ov45 / denom, 2),
        overhang_60_area_mm2=round(ov60, 1),
        overhang_60_pct=round(100.0 * ov60 / denom, 2),
        horizontal_ceiling_area_mm2=round(ceil_area, 1),
        bed_contact_area_mm2=round(bed_area, 1),
    )


def _rot_matrix_align_to_neg_z(normal: Vec3) -> tuple[Vec3, Vec3, Vec3]:
    """Build an orthonormal 3x3 rotation matrix mapping `normal` to (0, 0, -1)."""
    nx, ny, nz = normal
    mag = math.sqrt(nx * nx + ny * ny + nz * nz)
    if mag <= 1e-12:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    nx, ny, nz = nx / mag, ny / mag, nz / mag

    # Target vector is (0, 0, -1)
    if nz < -0.999999:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    if nz > 0.999999:
        return ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0))

    # Axis = normal x (0, 0, -1) = (-ny, nx, 0)
    ax, ay = -ny, nx
    amag = math.sqrt(ax * ax + ay * ay)
    ax, ay = ax / amag, ay / amag
    cos_t = -nz
    sin_t = math.sqrt(max(0.0, 1.0 - cos_t * cos_t))
    one_c = 1.0 - cos_t

    r0 = (cos_t + ax * ax * one_c, ax * ay * one_c, ay * sin_t)
    r1 = (ay * ax * one_c, cos_t + ay * ay * one_c, -ax * sin_t)
    r2 = (-ay * sin_t, ax * sin_t, cos_t)
    return (r0, r1, r2)


def _rotate_vertices(vertices: list[Vec3], rot: tuple[Vec3, Vec3, Vec3]) -> list[Vec3]:
    r0, r1, r2 = rot
    return [
        (
            r0[0] * x + r0[1] * y + r0[2] * z,
            r1[0] * x + r1[1] * y + r1[2] * z,
            r2[0] * x + r2[1] * y + r2[2] * z,
        )
        for x, y, z in vertices
    ]


def _discover_major_flat_normals(
    vertices: list[Vec3], triangles: list[Tri], max_extra: int = 4
) -> list[tuple[str, Vec3]]:
    """Find major non-axis-aligned planar face normal clusters by area."""
    buckets: dict[tuple[int, int, int], list[float]] = {}
    for i0, i1, i2 in triangles:
        v0, v1, v2 = vertices[i0], vertices[i1], vertices[i2]
        ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        mag = math.sqrt(nx * nx + ny * ny + nz * nz)
        if mag <= DEGENERATE_AREA_EPS:
            continue
        area = 0.5 * mag
        nux, nuy, nuz = nx / mag, ny / mag, nz / mag
        # Skip normals already nearly aligned with +/- X, +/- Y, +/- Z
        if max(abs(nux), abs(nuy), abs(nuz)) > 0.96:
            continue
        key = (round(nux * 10), round(nuy * 10), round(nuz * 10))
        acc = buckets.get(key)
        if acc is None:
            buckets[key] = [area, nux * area, nuy * area, nuz * area]
        else:
            acc[0] += area
            acc[1] += nux * area
            acc[2] += nuy * area
            acc[3] += nuz * area

    ranked = sorted(buckets.values(), key=lambda x: -x[0])
    out: list[tuple[str, Vec3]] = []
    for idx, acc in enumerate(ranked[:max_extra], start=1):
        area, sx, sy, sz = acc
        if area <= 1.0:
            continue
        mag = math.sqrt(sx * sx + sy * sy + sz * sz)
        if mag <= 1e-12:
            continue
        out.append((f"flat_face_{idx}", (sx / mag, sy / mag, sz / mag)))
    return out


def _orientation_score(
    ov: OverhangMetrics, total_area: float, fits_height: bool
) -> float:
    """Lower is better: weighted overhang %, ceiling %, and bed-contact bonus."""
    ceil_pct = (100.0 * ov.horizontal_ceiling_area_mm2 / total_area) if total_area > 0 else 0.0
    bed_pct = (100.0 * ov.bed_contact_area_mm2 / total_area) if total_area > 0 else 0.0
    penalty = 0.0 if fits_height else 1000.0
    score = ov.overhang_45_pct + 0.5 * ov.overhang_60_pct + 0.5 * ceil_pct - 0.1 * bed_pct + penalty
    return round(score, 2)


def evaluate_orientations(
    vertices: list[Vec3],
    triangles: list[Tri],
    total_area_mm2: float,
    printable_height_mm: float = 256.0,
    bed_contact_z_tolerance_mm: float = 0.5,
    improvement_min_pct: float = 1.0,
) -> OrientationReport:
    """Evaluate 90-degree axis rotations and major flat faces against current orientation."""
    rotations: list[tuple[str, tuple[Vec3, Vec3, Vec3]]] = [
        ("current", ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))),
        ("flip_x_180", ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0))),
        ("rot_x_90", ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))),
        ("rot_x_270", ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0))),
        ("rot_y_90", ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0))),
        ("rot_y_270", ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0))),
    ]

    for face_name, normal in _discover_major_flat_normals(vertices, triangles):
        rotations.append((face_name, _rot_matrix_align_to_neg_z(normal)))

    candidates: list[OrientationCandidate] = []
    current_cand: OrientationCandidate | None = None
    flip_x_cand: OrientationCandidate | None = None

    for name, rot in rotations:
        rverts = vertices if name == "current" else _rotate_vertices(vertices, rot)
        zs = [v[2] for v in rverts] if rverts else [0.0]
        size_z = round(max(zs) - min(zs), 2)
        fits_height = size_z <= printable_height_mm + 1e-6
        ov = compute_overhangs(
            rverts, triangles, bed_contact_z_tolerance_mm=bed_contact_z_tolerance_mm
        )
        score = _orientation_score(ov, total_area_mm2, fits_height)
        cand = OrientationCandidate(
            name=name,
            overhang_45_area_mm2=ov.overhang_45_area_mm2,
            overhang_45_pct=ov.overhang_45_pct,
            overhang_60_area_mm2=ov.overhang_60_area_mm2,
            overhang_60_pct=ov.overhang_60_pct,
            horizontal_ceiling_area_mm2=ov.horizontal_ceiling_area_mm2,
            bed_contact_area_mm2=ov.bed_contact_area_mm2,
            size_z_mm=size_z,
            fits_height=fits_height,
            score=score,
        )
        candidates.append(cand)
        if name == "current":
            current_cand = cand
        elif name == "flip_x_180":
            flip_x_cand = cand

    assert current_cand is not None
    # Deterministic ranking: score ascending, then overhang_45_pct, then name
    ranked = sorted(candidates, key=lambda c: (c.score, c.overhang_45_pct, c.name))
    best = ranked[0]
    reduction = round(current_cand.overhang_45_pct - best.overhang_45_pct, 2)
    better = (
        best.name != "current"
        and best.fits_height
        and reduction >= improvement_min_pct
    )

    return OrientationReport(
        current_score=current_cand.score,
        best_orientation=best.name,
        best_score=best.score,
        better_orientation_available=better,
        overhang_45_reduction_pct=max(0.0, reduction),
        flip_x_180=flip_x_cand,
        candidates=candidates,
    )


def _ray_triangle_intersect(
    orig: Vec3,
    direction: Vec3,
    v0: Vec3,
    v1: Vec3,
    v2: Vec3,
) -> float | None:
    """Möller–Trumbore ray-triangle intersection returning hit distance t > 0 or None."""
    e1x, e1y, e1z = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
    e2x, e2y, e2z = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
    dx, dy, dz = direction

    px = dy * e2z - dz * e2y
    py = dz * e2x - dx * e2z
    pz = dx * e2y - dy * e2x
    det = e1x * px + e1y * py + e1z * pz
    if -1e-10 < det < 1e-10:
        return None
    inv_det = 1.0 / det

    tx, ty, tz = orig[0] - v0[0], orig[1] - v0[1], orig[2] - v0[2]
    u = (tx * px + ty * py + tz * pz) * inv_det
    if u < 0.0 or u > 1.0:
        return None

    qx = ty * e1z - tz * e1y
    qy = tz * e1x - tx * e1z
    qz = tx * e1y - ty * e1x
    v = (dx * qx + dy * qy + dz * qz) * inv_det
    if v < 0.0 or u + v > 1.0:
        return None

    t = (e2x * qx + e2y * qy + e2z * qz) * inv_det
    if t <= 1e-7:
        return None
    return t


def estimate_wall_thickness(
    vertices: list[Vec3],
    triangles: list[Tri],
    sample_count: int = 300,
    min_hit_mm: float = 0.05,
) -> WallThicknessMetrics:
    """Estimate wall thickness via deterministic inward opposing-ray sampling with a 3D grid."""
    if not vertices or not triangles:
        return WallThicknessMetrics(None, None, None, 0, 0)

    tri_data: list[tuple[int, Vec3, Vec3, Vec3, Vec3, Vec3, float]] = []
    # (tri_idx, v0, v1, v2, centroid, unit_normal, area)
    total_area = 0.0
    for idx, (i0, i1, i2) in enumerate(triangles):
        v0, v1, v2 = vertices[i0], vertices[i1], vertices[i2]
        ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        mag = math.sqrt(nx * nx + ny * ny + nz * nz)
        if mag <= DEGENERATE_AREA_EPS:
            continue
        area = 0.5 * mag
        total_area += area
        c = (
            (v0[0] + v1[0] + v2[0]) / 3.0,
            (v0[1] + v1[1] + v2[1]) / 3.0,
            (v0[2] + v1[2] + v2[2]) / 3.0,
        )
        n = (nx / mag, ny / mag, nz / mag)
        tri_data.append((idx, v0, v1, v2, c, n, area))

    if not tri_data or total_area <= 0.0:
        return WallThicknessMetrics(None, None, None, 0, 0)

    # Build a 3D uniform spatial grid over the mesh bounding box
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    span_x = max(max_x - min_x, 1e-3)
    span_y = max(max_y - min_y, 1e-3)
    span_z = max(max_z - min_z, 1e-3)

    grid_n = 16
    cx_size = span_x / grid_n
    cy_size = span_y / grid_n
    cz_size = span_z / grid_n

    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for local_i, (_, v0, v1, v2, _, _, _) in enumerate(tri_data):
        ix0 = max(0, min(grid_n - 1, int((min(v0[0], v1[0], v2[0]) - min_x) / cx_size)))
        ix1 = max(0, min(grid_n - 1, int((max(v0[0], v1[0], v2[0]) - min_x) / cx_size)))
        iy0 = max(0, min(grid_n - 1, int((min(v0[1], v1[1], v2[1]) - min_y) / cy_size)))
        iy1 = max(0, min(grid_n - 1, int((max(v0[1], v1[1], v2[1]) - min_y) / cy_size)))
        iz0 = max(0, min(grid_n - 1, int((min(v0[2], v1[2], v2[2]) - min_z) / cz_size)))
        iz1 = max(0, min(grid_n - 1, int((max(v0[2], v1[2], v2[2]) - min_z) / cz_size)))
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                for iz in range(iz0, iz1 + 1):
                    grid[(ix, iy, iz)].append(local_i)

    # Deterministic area-stratified sampling of triangles
    n_samples = min(sample_count, len(tri_data))
    sampled_indices: list[int] = []
    if n_samples >= len(tri_data):
        sampled_indices = list(range(len(tri_data)))
    else:
        step = total_area / n_samples
        target = 0.5 * step
        acc = 0.0
        cur_i = 0
        for _ in range(n_samples):
            while cur_i < len(tri_data) - 1 and acc + tri_data[cur_i][6] < target:
                acc += tri_data[cur_i][6]
                cur_i += 1
            sampled_indices.append(cur_i)
            target += step

    def _cast_ray(
        src_local_i: int, orig: Vec3, direction: Vec3, src_normal: Vec3
    ) -> float | None:
        # 3D Amanatides-Woo DDA grid traversal
        ox, oy, oz = orig
        dx, dy, dz = direction

        ix = max(0, min(grid_n - 1, int((ox - min_x) / cx_size)))
        iy = max(0, min(grid_n - 1, int((oy - min_y) / cy_size)))
        iz = max(0, min(grid_n - 1, int((oz - min_z) / cz_size)))

        step_x = 1 if dx > 0 else (-1 if dx < 0 else 0)
        step_y = 1 if dy > 0 else (-1 if dy < 0 else 0)
        step_z = 1 if dz > 0 else (-1 if dz < 0 else 0)

        if step_x != 0:
            next_x = min_x + (ix + (1 if step_x > 0 else 0)) * cx_size
            t_max_x = (next_x - ox) / dx
            t_delta_x = abs(cx_size / dx)
        else:
            t_max_x = float("inf")
            t_delta_x = float("inf")

        if step_y != 0:
            next_y = min_y + (iy + (1 if step_y > 0 else 0)) * cy_size
            t_max_y = (next_y - oy) / dy
            t_delta_y = abs(cy_size / dy)
        else:
            t_max_y = float("inf")
            t_delta_y = float("inf")

        if step_z != 0:
            next_z = min_z + (iz + (1 if step_z > 0 else 0)) * cz_size
            t_max_z = (next_z - oz) / dz
            t_delta_z = abs(cz_size / dz)
        else:
            t_max_z = float("inf")
            t_delta_z = float("inf")

        best_t: float | None = None
        visited: set[int] = {src_local_i}
        snx, sny, snz = src_normal

        while 0 <= ix < grid_n and 0 <= iy < grid_n and 0 <= iz < grid_n:
            cell_tris = grid.get((ix, iy, iz))
            if cell_tris:
                for cand_i in cell_tris:
                    if cand_i in visited:
                        continue
                    visited.add(cand_i)
                    _, v0, v1, v2, _, cn, _ = tri_data[cand_i]
                    # Opposing wall check: hit normal should point roughly opposite src_normal
                    if snx * cn[0] + sny * cn[1] + snz * cn[2] >= -0.5:
                        continue
                    t = _ray_triangle_intersect(orig, direction, v0, v1, v2)
                    if t is not None and t >= min_hit_mm:
                        if best_t is None or t < best_t:
                            best_t = t

            next_t = min(t_max_x, t_max_y, t_max_z)
            if best_t is not None and best_t <= next_t:
                return best_t

            if t_max_x <= t_max_y and t_max_x <= t_max_z:
                ix += step_x
                t_max_x += t_delta_x
            elif t_max_y <= t_max_z:
                iy += step_y
                t_max_y += t_delta_y
            else:
                iz += step_z
                t_max_z += t_delta_z

        return best_t

    hits: list[float] = []
    eps = 1e-4
    for local_i in sampled_indices:
        _, _, _, _, centroid, normal, _ = tri_data[local_i]
        orig = (
            centroid[0] - eps * normal[0],
            centroid[1] - eps * normal[1],
            centroid[2] - eps * normal[2],
        )
        direction = (-normal[0], -normal[1], -normal[2])
        t = _cast_ray(local_i, orig, direction, normal)
        if t is not None:
            hits.append(t)

    if not hits:
        return WallThicknessMetrics(None, None, None, len(sampled_indices), 0)

    hits.sort()
    p05_idx = max(0, int(0.05 * (len(hits) - 1)))
    med_idx = len(hits) // 2
    return WallThicknessMetrics(
        min_wall_thickness_mm=round(hits[0], 2),
        p05_wall_thickness_mm=round(hits[p05_idx], 2),
        median_wall_thickness_mm=round(hits[med_idx], 2),
        sample_count=len(sampled_indices),
        valid_hits=len(hits),
    )


def compute_plate_clearance(
    obj: MeshObject,
    bbox: BoundingBox,
    plate: PlateSettings,
) -> ClearanceMetrics:
    """Compute brimmed footprint and XY/Z clearances against printable plate bounds."""
    plate_w = plate.printable_width_mm
    plate_d = plate.printable_depth_mm
    plate_h = plate.printable_height_mm

    if obj.placement_source == "centered_virtual_plate":
        part_x0 = (plate_w - bbox.size_x) / 2.0
        part_x1 = part_x0 + bbox.size_x
        part_y0 = (plate_d - bbox.size_y) / 2.0
        part_y1 = part_y0 + bbox.size_y
    else:
        # Handle BambuStudio multi-plate horizontal layout offset: (plate_id - 1) * plate_w * 1.2
        x_offset = 0.0
        if obj.plate_id > 1 and bbox.min_x > plate_w:
            x_offset = (obj.plate_id - 1) * plate_w * 1.2
        part_x0 = bbox.min_x - x_offset
        part_x1 = bbox.max_x - x_offset
        part_y0 = bbox.min_y
        part_y1 = bbox.max_y

    brim_type_low = (plate.brim_type or "").lower()
    brim_active = (
        plate.brim_width_mm > 0.0
        and brim_type_low not in ("no_brim", "inner_only")
    )
    eff_brim = plate.brim_width_mm if brim_active else 0.0

    brim_x0 = part_x0 - eff_brim
    brim_x1 = part_x1 + eff_brim
    brim_y0 = part_y0 - eff_brim
    brim_y1 = part_y1 + eff_brim

    left_c = brim_x0
    right_c = plate_w - brim_x1
    front_c = brim_y0
    back_c = plate_d - brim_y1
    min_xy = min(left_c, right_c, front_c, back_c)
    height_c = plate_h - bbox.size_z

    return ClearanceMetrics(
        plate_id=obj.plate_id,
        placement_source=obj.placement_source,
        plate_width_mm=round(plate_w, 2),
        plate_depth_mm=round(plate_d, 2),
        plate_height_mm=round(plate_h, 2),
        brim_width_mm=round(eff_brim, 2),
        brim_active=brim_active,
        part_x_range_mm=(round(part_x0, 2), round(part_x1, 2)),
        part_y_range_mm=(round(part_y0, 2), round(part_y1, 2)),
        brimmed_x_range_mm=(round(brim_x0, 2), round(brim_x1, 2)),
        brimmed_y_range_mm=(round(brim_y0, 2), round(brim_y1, 2)),
        left_clearance_mm=round(left_c, 2),
        right_clearance_mm=round(right_c, 2),
        front_clearance_mm=round(front_c, 2),
        back_clearance_mm=round(back_c, 2),
        min_xy_clearance_mm=round(min_xy, 2),
        height_clearance_mm=round(height_c, 2),
    )


def check_metadata_part_count(
    title: str,
    description: str,
    actual_parts: int,
) -> MetadataPartCheck:
    """Detect multi-part hints in 3MF metadata and compare with actual build object count."""
    combined = f"{title} {description}".strip()
    if not combined:
        return MetadataPartCheck(None, actual_parts, "", False)

    expected_max: int | None = None
    matched_hint = ""
    for match in _MULTIPART_RE.finditer(combined):
        raw_num = match.group(1).lower()
        if raw_num.isdigit():
            val = int(raw_num)
        else:
            val = _WORD_TO_NUM.get(raw_num, 0)
        if val >= 2 and (expected_max is None or val > expected_max):
            expected_max = val
            matched_hint = match.group(0)

    mismatch = expected_max is not None and actual_parts < expected_max
    return MetadataPartCheck(
        expected_min_parts=expected_max,
        actual_parts=actual_parts,
        matched_hint=matched_hint,
        mismatch=mismatch,
    )
