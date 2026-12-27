"""STL and 3MF mesh geometry validator for Bambu Lab P2S build volume and printability."""

from __future__ import annotations

import math
import struct
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .safety import open_safe_zip, parse_safe_xml, read_safe_zip_member

P2S_BUILD_VOLUME_MM: Tuple[float, float, float] = (256.0, 256.0, 256.0)
DEGENERATE_AREA_EPSILON = 1e-9
BED_CONTACT_Z_TOLERANCE_MM = 0.2
BED_CONTACT_NORMAL_Z_MAX = -0.9
VERTEX_WELD_DECIMALS = 5

_CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
_PROD_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"

_UNIT_TO_MM: Dict[str, float] = {
    "micron": 0.001,
    "millimeter": 1.0,
    "centimeter": 10.0,
    "inch": 25.4,
    "foot": 304.8,
    "meter": 1000.0,
}

Vec3 = Tuple[float, float, float]
TriIdx = Tuple[int, int, int]
Mat3x4 = Tuple[
    float, float, float,
    float, float, float,
    float, float, float,
    float, float, float,
]

IDENTITY_TRANSFORM: Mat3x4 = (
    1.0, 0.0, 0.0,
    0.0, 1.0, 0.0,
    0.0, 0.0, 1.0,
    0.0, 0.0, 0.0,
)


@dataclass
class MeshData:
    """Indexed triangle mesh in millimeters."""

    vertices: List[Vec3]
    triangles: List[TriIdx]
    name: str = "mesh"
    plate_id: Optional[str] = None


@dataclass
class MeshMetrics:
    """Computed geometry and printability metrics."""

    vertex_count: int = 0
    triangle_count: int = 0
    object_count: int = 0
    plate_count: int = 1
    is_watertight: bool = False
    boundary_edge_count: int = 0
    non_manifold_edge_count: int = 0
    degenerate_triangle_count: int = 0
    bbox_min_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    bbox_max_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    dimensions_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    max_plate_dimensions_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    fits_build_volume: bool = False
    total_surface_area_mm2: float = 0.0
    bed_contact_area_mm2: float = 0.0
    overhang_45_area_mm2: float = 0.0
    overhang_60_area_mm2: float = 0.0
    overhang_45_ratio: float = 0.0
    overhang_60_ratio: float = 0.0


@dataclass
class MeshValidationResult:
    """Validation result for a single STL or 3MF file."""

    path: Path
    passed: bool
    metrics: MeshMetrics
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _parse_transform(attr: Optional[str]) -> Mat3x4:
    if not attr:
        return IDENTITY_TRANSFORM
    parts = [float(x) for x in attr.strip().split()]
    if len(parts) != 12:
        raise ValueError(f"Expected 12 numbers in 3MF transform matrix, got {len(parts)}.")
    return tuple(parts)  # type: ignore[return-value]


def _compose_transform(parent: Mat3x4, child: Mat3x4) -> Mat3x4:
    """Compose two 3MF row-vector affine transforms: v' = (v * child) * parent."""
    c00, c01, c02, c10, c11, c12, c20, c21, c22, c30, c31, c32 = child
    p00, p01, p02, p10, p11, p12, p20, p21, p22, p30, p31, p32 = parent
    return (
        c00 * p00 + c01 * p10 + c02 * p20,
        c00 * p01 + c01 * p11 + c02 * p21,
        c00 * p02 + c01 * p12 + c02 * p22,
        c10 * p00 + c11 * p10 + c12 * p20,
        c10 * p01 + c11 * p11 + c12 * p21,
        c10 * p02 + c11 * p12 + c12 * p22,
        c20 * p00 + c21 * p10 + c22 * p20,
        c20 * p01 + c21 * p11 + c22 * p21,
        c20 * p02 + c21 * p12 + c22 * p22,
        c30 * p00 + c31 * p10 + c32 * p20 + p30,
        c30 * p01 + c31 * p11 + c32 * p21 + p31,
        c30 * p02 + c31 * p12 + c32 * p22 + p32,
    )


def _apply_transform(v: Vec3, m: Mat3x4) -> Vec3:
    x, y, z = v
    return (
        x * m[0] + y * m[3] + z * m[6] + m[9],
        x * m[1] + y * m[4] + z * m[7] + m[10],
        x * m[2] + y * m[5] + z * m[8] + m[11],
    )


def _transform_det(m: Mat3x4) -> float:
    return (
        m[0] * (m[4] * m[8] - m[5] * m[7])
        - m[1] * (m[3] * m[8] - m[5] * m[6])
        + m[2] * (m[3] * m[7] - m[4] * m[6])
    )


def load_stl(path: Path) -> MeshData:
    """Load a binary or ASCII STL file into an indexed, vertex-welded MeshData."""
    raw = path.read_bytes()
    if len(raw) >= 84:
        tri_count = struct.unpack("<I", raw[80:84])[0]
        if 84 + tri_count * 50 == len(raw):
            return _parse_binary_stl(raw, tri_count, path.name)
    return _parse_ascii_stl(raw, path.name)


def _weld_triangles(raw_tris: Iterable[Tuple[Vec3, Vec3, Vec3]], name: str) -> MeshData:
    vert_map: Dict[Tuple[float, float, float], int] = {}
    vertices: List[Vec3] = []
    triangles: List[TriIdx] = []

    def get_idx(v: Vec3) -> int:
        key = (
            round(v[0], VERTEX_WELD_DECIMALS),
            round(v[1], VERTEX_WELD_DECIMALS),
            round(v[2], VERTEX_WELD_DECIMALS),
        )
        idx = vert_map.get(key)
        if idx is None:
            idx = len(vertices)
            vert_map[key] = idx
            vertices.append(v)
        return idx

    for v1, v2, v3 in raw_tris:
        triangles.append((get_idx(v1), get_idx(v2), get_idx(v3)))

    return MeshData(vertices=vertices, triangles=triangles, name=name)


def _parse_binary_stl(raw: bytes, tri_count: int, name: str) -> MeshData:
    body = memoryview(raw)[84 : 84 + tri_count * 50]
    raw_tris = (
        (
            (rec[3], rec[4], rec[5]),
            (rec[6], rec[7], rec[8]),
            (rec[9], rec[10], rec[11]),
        )
        for rec in struct.iter_unpack("<12fH", body)
    )
    return _weld_triangles(raw_tris, name)


def _parse_ascii_stl(raw: bytes, name: str) -> MeshData:
    text = raw.decode("utf-8", errors="replace")
    raw_tris: List[Tuple[Vec3, Vec3, Vec3]] = []
    current: List[Vec3] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("vertex "):
            parts = stripped.split()
            if len(parts) >= 4:
                current.append((float(parts[1]), float(parts[2]), float(parts[3])))
                if len(current) == 3:
                    raw_tris.append((current[0], current[1], current[2]))
                    current = []
    if not raw_tris:
        raise ValueError(f"STL file {name!r} contains no valid triangles.")
    return _weld_triangles(raw_tris, name)


def _load_plate_map(zf: zipfile.ZipFile) -> Dict[str, str]:
    """Read optional Bambu Studio Metadata/model_settings.config plate -> object_id mapping."""
    if "Metadata/model_settings.config" not in zf.namelist():
        return {}
    try:
        root = parse_safe_xml(read_safe_zip_member(zf, "Metadata/model_settings.config"))
    except Exception:
        return {}
    obj_to_plate: Dict[str, str] = {}
    for plate in root.findall("plate"):
        plate_id = "1"
        for meta in plate.findall("metadata"):
            if meta.attrib.get("key") == "plater_id" and meta.attrib.get("value"):
                plate_id = meta.attrib["value"]
        for inst in plate.findall("model_instance"):
            for meta in inst.findall("metadata"):
                if meta.attrib.get("key") == "object_id" and meta.attrib.get("value"):
                    obj_to_plate[meta.attrib["value"]] = plate_id
    return obj_to_plate


def load_3mf_meshes(path: Path) -> List[MeshData]:
    """Load all build-item meshes from a 3MF archive with transforms applied."""
    with open_safe_zip(path) as zf:
        if "3D/3dmodel.model" not in zf.namelist():
            raise ValueError("3MF archive is missing required '3D/3dmodel.model'.")

        plate_map = _load_plate_map(zf)
        parsed_models: Dict[str, Tuple[float, Dict[str, object]]] = {}

        def get_model_objects(zip_path: str) -> Tuple[float, Dict[str, object]]:
            clean_path = zip_path.lstrip("/")
            if clean_path in parsed_models:
                return parsed_models[clean_path]
            root = parse_safe_xml(read_safe_zip_member(zf, clean_path))
            unit = root.attrib.get("unit", "millimeter").lower()
            scale = _UNIT_TO_MM.get(unit, 1.0)
            objs: Dict[str, object] = {}
            res = root.find(f"{{{_CORE_NS}}}resources")
            if res is not None:
                for obj in res.findall(f"{{{_CORE_NS}}}object"):
                    oid = obj.attrib.get("id")
                    if oid is not None:
                        objs[oid] = obj
            parsed_models[clean_path] = (scale, objs)
            return scale, objs

        def collect_object(
            zip_path: str,
            obj_id: str,
            transform: Mat3x4,
            out_verts: List[Vec3],
            out_tris: List[TriIdx],
            depth: int = 0,
        ) -> None:
            if depth > 16:
                raise ValueError("3MF component nesting exceeds maximum depth.")
            scale, objs = get_model_objects(zip_path)
            obj = objs.get(obj_id)
            if obj is None:
                return
            mesh_el = obj.find(f"{{{_CORE_NS}}}mesh")  # type: ignore[attr-defined]
            if mesh_el is not None:
                verts_el = mesh_el.find(f"{{{_CORE_NS}}}vertices")
                tris_el = mesh_el.find(f"{{{_CORE_NS}}}triangles")
                if verts_el is not None and tris_el is not None:
                    offset = len(out_verts)
                    for v in verts_el.findall(f"{{{_CORE_NS}}}vertex"):
                        vx = float(v.attrib["x"]) * scale
                        vy = float(v.attrib["y"]) * scale
                        vz = float(v.attrib["z"]) * scale
                        out_verts.append(_apply_transform((vx, vy, vz), transform))
                    flip = _transform_det(transform) < 0
                    for t in tris_el.findall(f"{{{_CORE_NS}}}triangle"):
                        i1 = offset + int(t.attrib["v1"])
                        i2 = offset + int(t.attrib["v2"])
                        i3 = offset + int(t.attrib["v3"])
                        if flip:
                            out_tris.append((i1, i3, i2))
                        else:
                            out_tris.append((i1, i2, i3))
            comps_el = obj.find(f"{{{_CORE_NS}}}components")  # type: ignore[attr-defined]
            if comps_el is not None:
                for comp in comps_el.findall(f"{{{_CORE_NS}}}component"):
                    comp_path = comp.attrib.get(f"{{{_PROD_NS}}}path", zip_path)
                    comp_oid = comp.attrib["objectid"]
                    comp_tf = _parse_transform(comp.attrib.get("transform"))
                    combined_tf = _compose_transform(transform, comp_tf)
                    collect_object(comp_path, comp_oid, combined_tf, out_verts, out_tris, depth + 1)

        root = parse_safe_xml(read_safe_zip_member(zf, "3D/3dmodel.model"))
        build_el = root.find(f"{{{_CORE_NS}}}build")
        meshes: List[MeshData] = []
        if build_el is not None:
            items = build_el.findall(f"{{{_CORE_NS}}}item")
            for idx, item in enumerate(items):
                oid = item.attrib["objectid"]
                item_tf = _parse_transform(item.attrib.get("transform"))
                verts: List[Vec3] = []
                tris: List[TriIdx] = []
                collect_object("3D/3dmodel.model", oid, item_tf, verts, tris)
                if tris:
                    meshes.append(
                        MeshData(
                            vertices=verts,
                            triangles=tris,
                            name=f"object_{oid}_{idx}",
                            plate_id=plate_map.get(oid, "1"),
                        )
                    )
        if not meshes:
            # Fallback: load all direct mesh objects in 3D/3dmodel.model
            _, objs = get_model_objects("3D/3dmodel.model")
            for oid in objs:
                verts = []
                tris = []
                collect_object("3D/3dmodel.model", oid, IDENTITY_TRANSFORM, verts, tris)
                if tris:
                    meshes.append(MeshData(vertices=verts, triangles=tris, name=f"object_{oid}", plate_id="1"))
        if not meshes:
            raise ValueError("3MF archive contains no mesh geometry.")
        return meshes


def _compute_bbox(vertices: Sequence[Vec3]) -> Tuple[Vec3, Vec3, Vec3]:
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    bmin = (min(xs), min(ys), min(zs))
    bmax = (max(xs), max(ys), max(zs))
    dims = (bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2])
    return bmin, bmax, dims


def analyze_meshes(
    meshes: Sequence[MeshData],
    build_volume_mm: Tuple[float, float, float] = P2S_BUILD_VOLUME_MM,
) -> MeshMetrics:
    """Compute topology, build-volume fit, bed contact, and overhang metrics."""
    if not meshes:
        return MeshMetrics()

    total_verts = 0
    total_tris = 0
    boundary_edges = 0
    non_manifold_edges = 0
    degenerate_tris = 0
    total_area = 0.0
    bed_contact_area = 0.0
    overhang_45_area = 0.0
    overhang_60_area = 0.0

    sin_45 = math.sin(math.radians(45.0))
    sin_60 = math.sin(math.radians(60.0))

    all_vertices: List[Vec3] = []
    plate_vertices: Dict[str, List[Vec3]] = defaultdict(list)

    for mesh in meshes:
        verts = mesh.vertices
        tris = mesh.triangles
        total_verts += len(verts)
        total_tris += len(tris)
        all_vertices.extend(verts)
        plate_key = mesh.plate_id or "1"
        plate_vertices[plate_key].extend(verts)

        if not verts or not tris:
            continue

        min_z = min(v[2] for v in verts)
        undirected: Counter[Tuple[int, int]] = Counter()
        directed: Counter[Tuple[int, int]] = Counter()

        for i1, i2, i3 in tris:
            if i1 == i2 or i2 == i3 or i3 == i1:
                degenerate_tris += 1
                continue
            v1, v2, v3 = verts[i1], verts[i2], verts[i3]

            # Edge vectors and cross product
            e1x, e1y, e1z = v2[0] - v1[0], v2[1] - v1[1], v2[2] - v1[2]
            e2x, e2y, e2z = v3[0] - v1[0], v3[1] - v1[1], v3[2] - v1[2]
            cx = e1y * e2z - e1z * e2y
            cy = e1z * e2x - e1x * e2z
            cz = e1x * e2y - e1y * e2x
            cross_len = math.sqrt(cx * cx + cy * cy + cz * cz)
            area = 0.5 * cross_len

            if area <= DEGENERATE_AREA_EPSILON:
                degenerate_tris += 1
                continue

            total_area += area
            nz = cz / cross_len

            # Edge topology counts
            for a, b in ((i1, i2), (i2, i3), (i3, i1)):
                undirected[(a, b) if a < b else (b, a)] += 1
                directed[(a, b)] += 1

            # Bed contact vs overhang classification
            max_tri_z = max(v1[2], v2[2], v3[2])
            if max_tri_z <= min_z + BED_CONTACT_Z_TOLERANCE_MM and nz <= BED_CONTACT_NORMAL_Z_MAX:
                bed_contact_area += area
            elif nz < 0.0:
                down_proj = -nz
                if down_proj > sin_45:
                    overhang_45_area += area
                if down_proj > sin_60:
                    overhang_60_area += area

        for edge, count in undirected.items():
            if count == 1:
                boundary_edges += 1
            elif count > 2:
                non_manifold_edges += 1

        # Count directed half-edges with duplicate orientation on otherwise 2-face edges
        for (a, b), count in directed.items():
            if count > 1 and undirected[(a, b) if a < b else (b, a)] == 2:
                non_manifold_edges += 1

    bmin, bmax, global_dims = _compute_bbox(all_vertices)

    # Evaluate build volume fit per plate (handles multi-plate Bambu Studio 3MF files)
    max_px = max_py = max_pz = 0.0
    fits = True
    for pverts in plate_vertices.values():
        _, _, pdims = _compute_bbox(pverts)
        max_px = max(max_px, pdims[0])
        max_py = max(max_py, pdims[1])
        max_pz = max(max_pz, pdims[2])
        if (
            pdims[0] > build_volume_mm[0] + 1e-3
            or pdims[1] > build_volume_mm[1] + 1e-3
            or pdims[2] > build_volume_mm[2] + 1e-3
        ):
            fits = False

    is_watertight = total_tris > 0 and boundary_edges == 0 and non_manifold_edges == 0
    oh45_ratio = (overhang_45_area / total_area) if total_area > 0 else 0.0
    oh60_ratio = (overhang_60_area / total_area) if total_area > 0 else 0.0

    return MeshMetrics(
        vertex_count=total_verts,
        triangle_count=total_tris,
        object_count=len(meshes),
        plate_count=len(plate_vertices),
        is_watertight=is_watertight,
        boundary_edge_count=boundary_edges,
        non_manifold_edge_count=non_manifold_edges,
        degenerate_triangle_count=degenerate_tris,
        bbox_min_mm=tuple(round(v, 3) for v in bmin),  # type: ignore[arg-type]
        bbox_max_mm=tuple(round(v, 3) for v in bmax),  # type: ignore[arg-type]
        dimensions_mm=tuple(round(v, 3) for v in global_dims),  # type: ignore[arg-type]
        max_plate_dimensions_mm=(round(max_px, 3), round(max_py, 3), round(max_pz, 3)),
        fits_build_volume=fits,
        total_surface_area_mm2=round(total_area, 3),
        bed_contact_area_mm2=round(bed_contact_area, 3),
        overhang_45_area_mm2=round(overhang_45_area, 3),
        overhang_60_area_mm2=round(overhang_60_area, 3),
        overhang_45_ratio=round(oh45_ratio, 4),
        overhang_60_ratio=round(oh60_ratio, 4),
    )


def validate_mesh(
    path: Path,
    build_volume_mm: Tuple[float, float, float] = P2S_BUILD_VOLUME_MM,
) -> MeshValidationResult:
    """Parse an STL or 3MF file and validate mesh integrity and P2S build volume fit."""
    path = Path(path)
    suffix = path.suffix.lower()
    errors: List[str] = []
    warnings: List[str] = []

    try:
        if suffix == ".stl":
            meshes = [load_stl(path)]
        elif suffix == ".3mf":
            meshes = load_3mf_meshes(path)
        else:
            return MeshValidationResult(
                path=path,
                passed=False,
                metrics=MeshMetrics(),
                errors=[f"Unsupported mesh file extension: {suffix!r}"],
            )
    except Exception as exc:
        return MeshValidationResult(
            path=path,
            passed=False,
            metrics=MeshMetrics(),
            errors=[f"Failed to parse mesh: {exc}"],
        )

    metrics = analyze_meshes(meshes, build_volume_mm=build_volume_mm)

    if metrics.triangle_count == 0:
        errors.append("Mesh contains zero triangles.")
    if not metrics.is_watertight:
        errors.append(
            f"Mesh is not watertight (boundary_edges={metrics.boundary_edge_count}, "
            f"non_manifold_edges={metrics.non_manifold_edge_count})."
        )
    if metrics.non_manifold_edge_count > 0:
        errors.append(f"Mesh has {metrics.non_manifold_edge_count} non-manifold edge(s).")
    if metrics.degenerate_triangle_count > 0:
        errors.append(f"Mesh has {metrics.degenerate_triangle_count} degenerate triangle(s).")
    if not metrics.fits_build_volume:
        bx, by, bz = build_volume_mm
        dx, dy, dz = metrics.max_plate_dimensions_mm
        errors.append(
            f"Mesh exceeds Bambu Lab P2S build volume ({bx:.0f}x{by:.0f}x{bz:.0f} mm): "
            f"max plate extent is {dx:.2f}x{dy:.2f}x{dz:.2f} mm."
        )

    if metrics.bed_contact_area_mm2 <= 1.0:
        warnings.append(
            f"Very small bed contact area ({metrics.bed_contact_area_mm2:.2f} mm²); "
            "brim or reorientation recommended."
        )
    if metrics.overhang_60_ratio > 0.05:
        warnings.append(
            f"Significant steep overhangs >60° ({metrics.overhang_60_ratio * 100:.1f}% of surface area); "
            "supports may be required."
        )
    elif metrics.overhang_45_ratio > 0.15:
        warnings.append(
            f"Moderate overhangs >45° ({metrics.overhang_45_ratio * 100:.1f}% of surface area)."
        )

    return MeshValidationResult(
        path=path,
        passed=len(errors) == 0,
        metrics=metrics,
        errors=errors,
        warnings=warnings,
    )
