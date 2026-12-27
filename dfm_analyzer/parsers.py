"""Safe parsers for binary STL, ASCII STL, and 3MF archives."""

from __future__ import annotations

import html
import json
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .models import MeshObject, ParsedModelFile, PlateSettings, Tri, Vec3

MAX_ZIP_MEMBER_BYTES = 100 * 1024 * 1024  # 100 MB safety cap per archive entry
CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
XML_NS = {"m": CORE_NS, "p": PROD_NS}

IDENTITY_MATRIX: tuple[float, ...] = (
    1.0, 0.0, 0.0,
    0.0, 1.0, 0.0,
    0.0, 0.0, 1.0,
    0.0, 0.0, 0.0,
)

_UNSAFE_XML_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def _safe_parse_xml(raw_bytes: bytes, source_label: str) -> ET.Element:
    """Parse XML bytes while rejecting DTD/ENTITY declarations."""
    if _UNSAFE_XML_RE.search(raw_bytes):
        raise ValueError(
            f"Refusing to parse XML with DTD/ENTITY declaration in {source_label}"
        )
    return ET.fromstring(raw_bytes)


def _safe_read_zip_member(zf: zipfile.ZipFile, member_name: str) -> bytes:
    """Read a ZIP member with path traversal and size checks."""
    norm = member_name.lstrip("/").replace("\\", "/")
    parts = norm.split("/")
    if ".." in parts:
        raise ValueError(f"Unsafe ZIP member path: {member_name}")
    info = zf.getinfo(norm)
    if info.file_size > MAX_ZIP_MEMBER_BYTES:
        raise ValueError(
            f"ZIP member '{norm}' exceeds safety limit ({info.file_size} bytes)"
        )
    return zf.read(norm)


def _parse_matrix(text: str | None) -> tuple[float, ...]:
    if not text:
        return IDENTITY_MATRIX
    vals = [float(tok) for tok in text.strip().split()]
    if len(vals) != 12:
        raise ValueError(f"Expected 12 floats in 3MF transform matrix, got {len(vals)}")
    return tuple(vals)


def _multiply_matrices(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    """Compose 3MF row-vector affine transforms: apply `a` first, then `b`."""
    out = [0.0] * 12
    for i in range(3):
        ai0, ai1, ai2 = a[i * 3], a[i * 3 + 1], a[i * 3 + 2]
        for j in range(3):
            out[i * 3 + j] = ai0 * b[j] + ai1 * b[3 + j] + ai2 * b[6 + j]
    ax, ay, az = a[9], a[10], a[11]
    for j in range(3):
        out[9 + j] = ax * b[j] + ay * b[3 + j] + az * b[6 + j] + b[9 + j]
    return tuple(out)


def _apply_matrix(v: Vec3, m: tuple[float, ...]) -> Vec3:
    x, y, z = v
    return (
        x * m[0] + y * m[3] + z * m[6] + m[9],
        x * m[1] + y * m[4] + z * m[7] + m[10],
        x * m[2] + y * m[5] + z * m[8] + m[11],
    )


def _clean_html_metadata(raw: str) -> str:
    """Unescape potentially double-escaped HTML metadata and strip tags."""
    text = html.unescape(html.unescape(raw or ""))
    text = _HTML_TAG_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


def _parse_stl_binary(data: bytes) -> tuple[list[Vec3], list[Tri]]:
    ntris = struct.unpack_from("<I", data, 80)[0]
    verts: list[Vec3] = []
    tris: list[Tri] = []
    vmap: dict[tuple[float, float, float], int] = {}
    offset = 84
    unpack = struct.unpack_from
    for _ in range(ntris):
        _, _, _, x0, y0, z0, x1, y1, z1, x2, y2, z2, _ = unpack("<12fH", data, offset)
        offset += 50
        tri_idx: list[int] = []
        for x, y, z in ((x0, y0, z0), (x1, y1, z1), (x2, y2, z2)):
            key = (round(x, 6), round(y, 6), round(z, 6))
            idx = vmap.get(key)
            if idx is None:
                idx = len(verts)
                vmap[key] = idx
                verts.append((float(x), float(y), float(z)))
            tri_idx.append(idx)
        tris.append((tri_idx[0], tri_idx[1], tri_idx[2]))
    return verts, tris


def _parse_stl_ascii(data: bytes) -> tuple[list[Vec3], list[Tri]]:
    text = data.decode("utf-8", errors="replace")
    verts: list[Vec3] = []
    tris: list[Tri] = []
    vmap: dict[tuple[float, float, float], int] = {}
    current_tri: list[int] = []

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if low.startswith("vertex "):
            parts = stripped.split()
            if len(parts) >= 4:
                x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                key = (round(x, 6), round(y, 6), round(z, 6))
                idx = vmap.get(key)
                if idx is None:
                    idx = len(verts)
                    vmap[key] = idx
                    verts.append((x, y, z))
                current_tri.append(idx)
                if len(current_tri) == 3:
                    tris.append((current_tri[0], current_tri[1], current_tri[2]))
                    current_tri = []
        elif low.startswith("endloop") or low.startswith("endfacet"):
            current_tri = []

    return verts, tris


def parse_stl(file_path: str | Path, display_path: str | None = None) -> ParsedModelFile:
    """Parse a binary or ASCII STL file into a single-object ParsedModelFile."""
    path = Path(file_path)
    data = path.read_bytes()
    rel = display_path or path.as_posix()

    is_binary = False
    if len(data) >= 84:
        ntris = struct.unpack_from("<I", data, 80)[0]
        if 84 + 50 * ntris == len(data):
            is_binary = True

    if is_binary:
        verts, tris = _parse_stl_binary(data)
        fmt = "stl_binary"
    else:
        verts, tris = _parse_stl_ascii(data)
        fmt = "stl_ascii"

    obj = MeshObject(
        object_id="1",
        name=path.stem,
        source_path=rel,
        vertices=verts,
        triangles=tris,
        plate_id=1,
        placement_source="centered_virtual_plate",
    )
    return ParsedModelFile(
        path=rel,
        file_format=fmt,
        objects=[obj],
        plate_settings=None,
    )


def _parse_project_settings(zf: zipfile.ZipFile) -> PlateSettings | None:
    if "Metadata/project_settings.config" not in zf.namelist():
        return None
    raw = _safe_read_zip_member(zf, "Metadata/project_settings.config")
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        return None

    width = 256.0
    depth = 256.0
    printable_area = data.get("printable_area")
    if isinstance(printable_area, list) and printable_area:
        xs: list[float] = []
        ys: list[float] = []
        for entry in printable_area:
            if isinstance(entry, str) and "x" in entry:
                sx, sy = entry.split("x", 1)
                try:
                    xs.append(float(sx))
                    ys.append(float(sy))
                except ValueError:
                    pass
        if xs and ys:
            width = max(xs) - min(xs)
            depth = max(ys) - min(ys)

    def _first_float(val: Any, default: float) -> float:
        if isinstance(val, list) and val:
            val = val[0]
        try:
            return float(val)
        except (TypeError, ValueError):
            return default

    def _first_str(val: Any, default: str = "") -> str:
        if isinstance(val, list) and val:
            val = val[0]
        return str(val) if val is not None else default

    return PlateSettings(
        printable_width_mm=width,
        printable_depth_mm=depth,
        printable_height_mm=_first_float(data.get("printable_height"), 256.0),
        brim_width_mm=_first_float(data.get("brim_width"), 0.0),
        brim_type=_first_str(data.get("brim_type"), "no_brim"),
        nozzle_diameter_mm=_first_float(data.get("nozzle_diameter"), 0.4),
        filament_type=_first_str(data.get("filament_type"), ""),
        printer_model=_first_str(data.get("printer_model"), ""),
        source="Metadata/project_settings.config",
    )


def _parse_model_settings(
    zf: zipfile.ZipFile,
) -> tuple[dict[str, str], dict[str, int]]:
    """Extract object_id -> friendly name and object_id -> 1-based plate_id."""
    names: dict[str, str] = {}
    plates: dict[str, int] = {}
    if "Metadata/model_settings.config" not in zf.namelist():
        return names, plates

    raw = _safe_read_zip_member(zf, "Metadata/model_settings.config")
    root = _safe_parse_xml(raw, "Metadata/model_settings.config")

    for obj_el in root.findall("object"):
        oid = obj_el.attrib.get("id")
        if not oid:
            continue
        for meta in obj_el.findall("metadata"):
            if meta.attrib.get("key") == "name" and meta.attrib.get("value"):
                names[oid] = meta.attrib["value"]
                break

    for plate_el in root.findall("plate"):
        plate_id = 1
        for meta in plate_el.findall("metadata"):
            if meta.attrib.get("key") == "plater_id":
                try:
                    plate_id = int(meta.attrib.get("value", "1"))
                except ValueError:
                    plate_id = 1
                break
        for inst in plate_el.findall("model_instance"):
            for meta in inst.findall("metadata"):
                if meta.attrib.get("key") == "object_id" and meta.attrib.get("value"):
                    plates[meta.attrib["value"]] = plate_id

    return names, plates


def _extract_mesh_from_object_el(
    obj_el: ET.Element,
) -> tuple[list[Vec3], list[Tri]] | None:
    mesh_el = obj_el.find("m:mesh", XML_NS)
    if mesh_el is None:
        return None
    verts: list[Vec3] = []
    for v_el in mesh_el.findall("m:vertices/m:vertex", XML_NS):
        verts.append(
            (
                float(v_el.attrib["x"]),
                float(v_el.attrib["y"]),
                float(v_el.attrib["z"]),
            )
        )
    tris: list[Tri] = []
    for t_el in mesh_el.findall("m:triangles/m:triangle", XML_NS):
        tris.append(
            (
                int(t_el.attrib["v1"]),
                int(t_el.attrib["v2"]),
                int(t_el.attrib["v3"]),
            )
        )
    return verts, tris


def parse_3mf(file_path: str | Path, display_path: str | None = None) -> ParsedModelFile:
    """Parse a 3MF archive, applying component and build item transforms."""
    path = Path(file_path)
    rel = display_path or path.as_posix()

    with zipfile.ZipFile(path, "r") as zf:
        if "3D/3dmodel.model" not in zf.namelist():
            raise ValueError(f"3MF archive missing '3D/3dmodel.model': {rel}")

        model_cache: dict[str, ET.Element] = {}

        def _get_model_root(member_path: str) -> ET.Element:
            norm = member_path.lstrip("/").replace("\\", "/")
            if norm not in model_cache:
                raw = _safe_read_zip_member(zf, norm)
                model_cache[norm] = _safe_parse_xml(raw, f"{rel}:{norm}")
            return model_cache[norm]

        root = _get_model_root("3D/3dmodel.model")

        raw_meta: dict[str, str] = {}
        for m_el in root.findall("m:metadata", XML_NS):
            key = m_el.attrib.get("name", "")
            if key:
                raw_meta[key] = (m_el.text or "").strip()

        meta_title = _clean_html_metadata(raw_meta.get("Title", ""))
        meta_desc = _clean_html_metadata(raw_meta.get("Description", ""))

        plate_settings = _parse_project_settings(zf)
        obj_names, obj_plates = _parse_model_settings(zf)

        def _resolve_object_meshes(
            model_path: str,
            object_id: str,
            parent_transform: tuple[float, ...],
            depth: int = 0,
        ) -> list[tuple[str, list[Vec3], list[Tri]]]:
            if depth > 16:
                raise ValueError(f"Exceeded max component nesting depth in {rel}")
            mroot = _get_model_root(model_path)
            target_el: ET.Element | None = None
            for cand in mroot.findall("m:resources/m:object", XML_NS):
                if cand.attrib.get("id") == object_id:
                    target_el = cand
                    break
            if target_el is None:
                return []

            results: list[tuple[str, list[Vec3], list[Tri]]] = []
            inline_mesh = _extract_mesh_from_object_el(target_el)
            if inline_mesh is not None:
                verts, tris = inline_mesh
                tverts = [_apply_matrix(v, parent_transform) for v in verts]
                results.append((model_path, tverts, tris))

            for comp in target_el.findall("m:components/m:component", XML_NS):
                c_oid = comp.attrib.get("objectid")
                if not c_oid:
                    continue
                c_path = comp.attrib.get(f"{{{PROD_NS}}}path") or model_path
                c_path = c_path.lstrip("/").replace("\\", "/")
                c_trans = _parse_matrix(comp.attrib.get("transform"))
                combined = _multiply_matrices(c_trans, parent_transform)
                results.extend(_resolve_object_meshes(c_path, c_oid, combined, depth + 1))

            return results

        objects: list[MeshObject] = []
        build_items = root.findall("m:build/m:item", XML_NS)

        for idx, item in enumerate(build_items, start=1):
            oid = item.attrib.get("objectid")
            if not oid:
                continue
            b_trans = _parse_matrix(item.attrib.get("transform"))
            resolved = _resolve_object_meshes("3D/3dmodel.model", oid, b_trans)
            if not resolved:
                continue

            # Combine multiple sub-components of the same build item into one mesh
            combined_verts: list[Vec3] = []
            combined_tris: list[Tri] = []
            src_paths: list[str] = []
            for spath, verts, tris in resolved:
                v_offset = len(combined_verts)
                combined_verts.extend(verts)
                combined_tris.extend(
                    (t0 + v_offset, t1 + v_offset, t2 + v_offset)
                    for t0, t1, t2 in tris
                )
                if spath not in src_paths:
                    src_paths.append(spath)

            friendly_name = obj_names.get(oid) or f"object_{oid}"
            plate_id = obj_plates.get(oid, 1)
            objects.append(
                MeshObject(
                    object_id=oid,
                    name=friendly_name,
                    source_path=", ".join(src_paths),
                    vertices=combined_verts,
                    triangles=combined_tris,
                    plate_id=plate_id,
                    placement_source="3mf_build_plate",
                )
            )

        return ParsedModelFile(
            path=rel,
            file_format="3mf",
            objects=objects,
            plate_settings=plate_settings,
            metadata_title=meta_title,
            metadata_description=meta_desc,
            raw_metadata=raw_meta,
        )


def parse_model_file(
    file_path: str | Path, display_path: str | None = None
) -> ParsedModelFile:
    """Dispatch parser by file extension (.3mf or .stl)."""
    path = Path(file_path)
    ext = path.suffix.lower()
    if ext == ".3mf":
        return parse_3mf(path, display_path=display_path)
    if ext == ".stl":
        return parse_stl(path, display_path=display_path)
    raise ValueError(f"Unsupported model format '{ext}': {path}")
