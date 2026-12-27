"""Bambu Studio / OrcaSlicer-kompatibles 3MF-Lesen, -Schreiben und -Validieren."""

from __future__ import annotations

import datetime
import json
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from .profiles import (
    P2S_BUILD_VOLUME_MM,
    P2S_PRINTER_MODEL,
    P2S_PRINTER_SETTINGS_ID,
)

NS_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
NS_PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
NS_BAMBU = "http://schemas.bambulab.com/package/2021"
NS_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"

PRESERVABLE_METADATA_KEYS = (
    "Title",
    "Designer",
    "Description",
    "Copyright",
    "License",
    "LicenseTerms",
    "CreationDate",
    "Origin",
)


@dataclass
class LoadedModelPart:
    name: str
    mesh: trimesh.Trimesh


@dataclass
class LoadedModel:
    parts: list[LoadedModelPart]
    metadata: dict[str, str] = field(default_factory=dict)
    source_format: str = "stl"


@dataclass
class ValidationResult:
    valid: bool
    path: Path
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _parse_3mf_transform(transform_str: str | None) -> np.ndarray:
    """Konvertiert einen 3MF-12-Werte-Transform-String in eine 4x4-Matrix."""
    mat = np.eye(4, dtype=float)
    if not transform_str:
        return mat
    vals = [float(x) for x in transform_str.strip().split()]
    if len(vals) != 12:
        return mat
    # 3MF speichert zeilenweise 4x3 (m00 m01 m02  m10 m11 m12  m20 m21 m22  m30 m31 m32)
    # für Zeilenvektoren [x y z 1] * M -> für Spaltenvektoren transponieren:
    mat[0, 0], mat[1, 0], mat[2, 0] = vals[0], vals[1], vals[2]
    mat[0, 1], mat[1, 1], mat[2, 1] = vals[3], vals[4], vals[5]
    mat[0, 2], mat[1, 2], mat[2, 2] = vals[6], vals[7], vals[8]
    mat[0, 3], mat[1, 3], mat[2, 3] = vals[9], vals[10], vals[11]
    return mat


def _parse_mesh_element(mesh_el: ET.Element) -> trimesh.Trimesh | None:
    ns = {"m": NS_CORE}
    verts_el = mesh_el.find("m:vertices", ns)
    tris_el = mesh_el.find("m:triangles", ns)
    if verts_el is None or tris_el is None:
        return None
    vertices = [
        [float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])]
        for v in verts_el.findall("m:vertex", ns)
    ]
    faces = [
        [int(t.attrib["v1"]), int(t.attrib["v2"]), int(t.attrib["v3"])]
        for t in tris_el.findall("m:triangle", ns)
    ]
    if not vertices or not faces:
        return None
    return trimesh.Trimesh(vertices=np.asarray(vertices, dtype=float), faces=np.asarray(faces, dtype=int), process=False)


def _load_objects_from_model_xml(xml_bytes: bytes) -> dict[str, tuple[trimesh.Trimesh | None, list[tuple[str | None, str, np.ndarray]]]]:
    """Liest Objekte (direkte Meshes oder Komponentenreferenzen) aus einer .model-XML."""
    root = ET.fromstring(xml_bytes)
    ns = {"m": NS_CORE}
    result: dict[str, tuple[trimesh.Trimesh | None, list[tuple[str | None, str, np.ndarray]]]] = {}
    for obj in root.findall(".//m:resources/m:object", ns):
        obj_id = obj.attrib.get("id", "")
        mesh_el = obj.find("m:mesh", ns)
        mesh = _parse_mesh_element(mesh_el) if mesh_el is not None else None
        components: list[tuple[str | None, str, np.ndarray]] = []
        comps_el = obj.find("m:components", ns)
        if comps_el is not None:
            for comp in comps_el.findall("m:component", ns):
                comp_path = comp.attrib.get(f"{{{NS_PROD}}}path")
                comp_obj_id = comp.attrib.get("objectid", "")
                comp_tf = _parse_3mf_transform(comp.attrib.get("transform"))
                components.append((comp_path, comp_obj_id, comp_tf))
        result[obj_id] = (mesh, components)
    return result


def load_model(path: Path) -> LoadedModel:
    """Lädt ein 3D-Modell aus `.stl` oder `.3mf` inklusive bekannter Quell-Metadaten."""
    suffix = path.suffix.lower()
    if suffix == ".stl":
        loaded = trimesh.load(path, force="mesh")
        if not isinstance(loaded, trimesh.Trimesh):
            raise ValueError(f"STL-Datei konnte nicht als Mesh geladen werden: {path}")
        return LoadedModel(
            parts=[LoadedModelPart(name=path.stem, mesh=loaded)],
            metadata={},
            source_format="stl",
        )

    if suffix != ".3mf":
        raise ValueError(f"Nicht unterstütztes Dateiformat: {path.suffix}")

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        model_path = "3D/3dmodel.model"
        if model_path not in names:
            candidates = [n for n in names if n.lower().endswith(".model")]
            if not candidates:
                raise ValueError(f"Keine .model-Datei im 3MF-Archiv gefunden: {path}")
            model_path = candidates[0]

        root_bytes = zf.read(model_path)
        root = ET.fromstring(root_bytes)
        ns = {"m": NS_CORE}

        # Vorhandene Quell-Metadaten bewahren (nichts erfinden)
        metadata: dict[str, str] = {}
        for meta in root.findall("m:metadata", ns):
            key = meta.attrib.get("name", "")
            val = (meta.text or "").strip()
            if key in PRESERVABLE_METADATA_KEYS and val:
                metadata[key] = val

        # Optional Objektnamen aus Metadata/model_settings.config lesen
        object_names: dict[str, str] = {}
        if "Metadata/model_settings.config" in names:
            try:
                ms_root = ET.fromstring(zf.read("Metadata/model_settings.config"))
                for obj_el in ms_root.findall("object"):
                    oid = obj_el.attrib.get("id", "")
                    for m_el in obj_el.findall("metadata"):
                        if m_el.attrib.get("key") == "name" and m_el.attrib.get("value"):
                            object_names[oid] = m_el.attrib["value"]
            except ET.ParseError:
                pass

        cache: dict[str, dict[str, tuple[trimesh.Trimesh | None, list[tuple[str | None, str, np.ndarray]]]]] = {
            model_path: _load_objects_from_model_xml(root_bytes)
        }

        def resolve_object(cur_file: str, obj_id: str, parent_tf: np.ndarray) -> list[trimesh.Trimesh]:
            if cur_file not in cache:
                clean = cur_file.lstrip("/")
                if clean not in names:
                    return []
                cache[cur_file] = _load_objects_from_model_xml(zf.read(clean))
            entry = cache[cur_file].get(obj_id)
            if entry is None:
                return []
            mesh, components = entry
            meshes: list[trimesh.Trimesh] = []
            if mesh is not None:
                m_copy = mesh.copy()
                m_copy.apply_transform(parent_tf)
                meshes.append(m_copy)
            for comp_path, comp_obj_id, comp_tf in components:
                next_file = comp_path.lstrip("/") if comp_path else cur_file
                meshes.extend(resolve_object(next_file, comp_obj_id, parent_tf @ comp_tf))
            return meshes

        parts: list[LoadedModelPart] = []
        build_items = root.findall(".//m:build/m:item", ns)
        if build_items:
            for idx, item in enumerate(build_items, start=1):
                oid = item.attrib.get("objectid", "")
                tf = _parse_3mf_transform(item.attrib.get("transform"))
                resolved = resolve_object(model_path, oid, tf)
                if not resolved:
                    continue
                combined = (
                    resolved[0]
                    if len(resolved) == 1
                    else trimesh.util.concatenate(resolved)
                )
                part_name = object_names.get(oid, f"{path.stem}_{idx}" if len(build_items) > 1 else path.stem)
                parts.append(LoadedModelPart(name=part_name, mesh=combined))
        else:
            # Fallback: alle Objekte aus resources einsammeln
            for oid in cache[model_path]:
                resolved = resolve_object(model_path, oid, np.eye(4))
                if resolved:
                    combined = resolved[0] if len(resolved) == 1 else trimesh.util.concatenate(resolved)
                    parts.append(LoadedModelPart(name=object_names.get(oid, path.stem), mesh=combined))

    if not parts:
        raise ValueError(f"Keine gültige 3D-Geometrie im 3MF-Archiv gefunden: {path}")

    return LoadedModel(parts=parts, metadata=metadata, source_format="3mf")


def _escape_xml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _format_object_model_xml(object_id: int, mesh: trimesh.Trimesh, obj_uuid: str) -> str:
    """Erzeugt eine Bambu-Studio-kompatible 3D/Objects/object_<n>.model-Datei."""
    verts = mesh.vertices
    faces = mesh.faces
    v_lines = [
        f'     <vertex x="{v[0]:.6f}" y="{v[1]:.6f}" z="{v[2]:.6f}"/>'
        for v in verts
    ]
    t_lines = [
        f'     <triangle v1="{int(f[0])}" v2="{int(f[1])}" v3="{int(f[2])}"/>'
        for f in faces
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{NS_CORE}" '
        f'xmlns:BambuStudio="{NS_BAMBU}" xmlns:p="{NS_PROD}" requiredextensions="p">\n'
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
        " <resources>\n"
        f'  <object id="{object_id}" p:UUID="{obj_uuid}" type="model">\n'
        "   <mesh>\n"
        "    <vertices>\n"
        + "\n".join(v_lines)
        + "\n    </vertices>\n"
        "    <triangles>\n"
        + "\n".join(t_lines)
        + "\n    </triangles>\n"
        "   </mesh>\n"
        "  </object>\n"
        " </resources>\n"
        "</model>\n"
    )


def write_p2s_3mf(
    output_path: Path,
    parts: list[LoadedModelPart],
    project_settings: dict[str, Any],
    *,
    source_metadata: dict[str, str] | None = None,
    source_filename: str = "",
) -> None:
    """Schreibt ein vollständiges Bambu-Studio-kompatibles `.3mf`-Archiv für den P2S."""
    if not parts:
        raise ValueError("Mindestens ein 3D-Teilobjekt ist erforderlich.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    meta = dict(source_metadata or {})

    # Jedes Teilobjekt in Bambu-Studio-Konvention aufteilen:
    # - Objekt-Mesh in `3D/Objects/object_<n>.model` lokal um (0, 0, 0) zentriert
    # - Weltposition (cx, cy, cz) im `<build><item transform="..."/>`
    prepared: list[dict[str, Any]] = []
    all_min_x, all_min_y = float("inf"), float("inf")
    all_max_x, all_max_y = float("-inf"), float("-inf")

    for idx, part in enumerate(parts, start=1):
        bounds = part.mesh.bounds
        center = (bounds[0] + bounds[1]) / 2.0
        local_mesh = part.mesh.copy()
        local_mesh.apply_translation(-center)

        all_min_x = min(all_min_x, float(bounds[0][0]))
        all_min_y = min(all_min_y, float(bounds[0][1]))
        all_max_x = max(all_max_x, float(bounds[1][0]))
        all_max_y = max(all_max_y, float(bounds[1][1]))

        ext = part.mesh.extents
        prepared.append(
            {
                "index": idx,
                "name": part.name,
                "local_mesh": local_mesh,
                "world_center": (float(center[0]), float(center[1]), float(center[2])),
                "bbox_xy": [float(bounds[0][0]), float(bounds[0][1]), float(bounds[1][0]), float(bounds[1][1])],
                "area_xy": float(ext[0] * ext[1]),
                "face_count": int(len(local_mesh.faces)),
                "wrapper_id": idx * 2,
                "mesh_obj_id": idx * 2 - 1,
                "file_path": f"/3D/Objects/object_{idx}.model",
                "wrapper_uuid": str(uuid.uuid5(uuid.NAMESPACE_OID, f"wrapper-{idx}-{part.name}")),
                "comp_uuid": str(uuid.uuid5(uuid.NAMESPACE_OID, f"comp-{idx}-{part.name}")),
                "mesh_uuid": str(uuid.uuid5(uuid.NAMESPACE_OID, f"mesh-{idx}-{part.name}")),
                "item_uuid": str(uuid.uuid5(uuid.NAMESPACE_OID, f"item-{idx}-{part.name}")),
                "part_uuid": str(uuid.uuid5(uuid.NAMESPACE_OID, f"part-{idx}-{part.name}")),
            }
        )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Types xmlns="{NS_CONTENT_TYPES}">\n'
        ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        ' <Default Extension="png" ContentType="image/png"/>\n'
        ' <Default Extension="gcode" ContentType="text/x.gcode"/>\n'
        "</Types>\n"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Relationships xmlns="{NS_RELS}">\n'
        ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        "</Relationships>\n"
    )

    model_rels_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<Relationships xmlns="{NS_RELS}">',
    ]
    for item in prepared:
        model_rels_lines.append(
            f' <Relationship Target="{item["file_path"]}" Id="rel-{item["index"]}" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        )
    model_rels_lines.append("</Relationships>\n")
    model_rels_xml = "\n".join(model_rels_lines)

    # 3D/3dmodel.model
    meta_lines = [
        ' <metadata name="Application">BambuStudio-02.09.02.65</metadata>',
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
        f' <metadata name="ModificationDate">{today}</metadata>',
    ]
    if "CreationDate" not in meta:
        meta_lines.append(f' <metadata name="CreationDate">{today}</metadata>')
    for k in PRESERVABLE_METADATA_KEYS:
        if k in meta:
            meta_lines.append(f' <metadata name="{k}">{_escape_xml(meta[k])}</metadata>')

    resource_lines: list[str] = []
    build_lines: list[str] = []
    for item in prepared:
        cx, cy, cz = item["world_center"]
        resource_lines.append(
            f'  <object id="{item["wrapper_id"]}" p:UUID="{item["wrapper_uuid"]}" type="model">\n'
            "   <components>\n"
            f'    <component p:path="{item["file_path"]}" objectid="{item["mesh_obj_id"]}" '
            f'p:UUID="{item["comp_uuid"]}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
            "   </components>\n"
            "  </object>"
        )
        build_lines.append(
            f'  <item objectid="{item["wrapper_id"]}" p:UUID="{item["item_uuid"]}" '
            f'transform="1 0 0 0 1 0 0 0 1 {cx:.6f} {cy:.6f} {cz:.6f}" printable="1"/>'
        )

    build_uuid = str(uuid.uuid5(uuid.NAMESPACE_OID, f"build-{output_path.name}"))
    main_model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{NS_CORE}" '
        f'xmlns:BambuStudio="{NS_BAMBU}" xmlns:p="{NS_PROD}" requiredextensions="p">\n'
        + "\n".join(meta_lines)
        + "\n <resources>\n"
        + "\n".join(resource_lines)
        + "\n </resources>\n"
        f' <build p:UUID="{build_uuid}">\n'
        + "\n".join(build_lines)
        + "\n </build>\n"
        "</model>\n"
    )

    # Metadata/model_settings.config
    ms_objects: list[str] = []
    ms_instances: list[str] = []
    ms_assemble: list[str] = []
    for item in prepared:
        safe_name = _escape_xml(item["name"])
        safe_src = _escape_xml(source_filename or item["name"])
        ms_objects.append(
            f'  <object id="{item["wrapper_id"]}">\n'
            f'    <metadata key="name" value="{safe_name}"/>\n'
            '    <metadata key="extruder" value="1"/>\n'
            f'    <metadata face_count="{item["face_count"]}"/>\n'
            f'    <part id="{item["mesh_obj_id"]}" subtype="normal_part" uuid="{item["part_uuid"]}">\n'
            f'      <metadata key="name" value="{safe_name}"/>\n'
            '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
            f'      <metadata key="source_file" value="{safe_src}"/>\n'
            f'      <metadata key="source_object_id" value="{item["index"] - 1}"/>\n'
            '      <metadata key="source_volume_id" value="0"/>\n'
            '      <metadata key="source_offset_x" value="0"/>\n'
            '      <metadata key="source_offset_y" value="0"/>\n'
            '      <metadata key="source_offset_z" value="0"/>\n'
            f'      <mesh_stat face_count="{item["face_count"]}" edges_fixed="0" '
            'degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>\n'
            "    </part>\n"
            "  </object>"
        )
        ms_instances.append(
            "    <model_instance>\n"
            f'      <metadata key="object_id" value="{item["wrapper_id"]}"/>\n'
            '      <metadata key="instance_id" value="0"/>\n'
            f'      <metadata key="identify_id" value="{100 + item["index"]}"/>\n'
            "    </model_instance>"
        )
        cx, cy, cz = item["world_center"]
        ms_assemble.append(
            f'   <assemble_item object_id="{item["wrapper_id"]}" instance_id="0" '
            f'transform="1 0 0 0 1 0 0 0 1 {cx:.6f} {cy:.6f} {cz:.6f}" offset="0 0 0" />'
        )

    model_settings_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        + "\n".join(ms_objects)
        + "\n  <plate>\n"
        '    <metadata key="plater_id" value="1"/>\n'
        '    <metadata key="plater_name" value=""/>\n'
        '    <metadata key="locked" value="false"/>\n'
        '    <metadata key="filament_map_mode" value="Auto For Flush"/>\n'
        '    <metadata key="filament_maps" value="1"/>\n'
        '    <metadata key="filament_volume_maps" value="0"/>\n'
        + "\n".join(ms_instances)
        + "\n  </plate>\n"
        "  <assemble>\n"
        + "\n".join(ms_assemble)
        + "\n  </assemble>\n"
        "</config>\n"
    )

    slice_info_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        "  <header>\n"
        '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n'
        '    <header_item key="X-BBL-Client-Version" value="02.09.02.65"/>\n'
        "  </header>\n"
        "</config>\n"
    )

    filament_seq_json = json.dumps(
        {"plate_1": {"nozzle_sequence": [], "optimal_assignment": [], "sequence": []}},
        separators=(",", ":"),
    )

    layer_height_f = float(project_settings.get("layer_height", "0.12"))
    plate_json = json.dumps(
        {
            "bbox_all": [all_min_x, all_min_y, all_max_x, all_max_y],
            "bbox_objects": [
                {
                    "area": item["area_xy"],
                    "bbox": item["bbox_xy"],
                    "id": 100 + item["index"],
                    "layer_height": layer_height_f,
                    "name": item["name"],
                }
                for item in prepared
            ],
            "bed_type": "textured_plate",
            "filament_colors": [],
            "filament_ids": [],
            "first_extruder": 0,
            "is_seq_print": False,
            "nozzle_diameter": 0.4,
            "version": 2,
        },
        separators=(",", ":"),
    )

    project_settings_json = json.dumps(project_settings, indent=4, sort_keys=True, ensure_ascii=False)

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("3D/3dmodel.model", main_model_xml)
        zf.writestr("3D/_rels/3dmodel.model.rels", model_rels_xml)
        for item in prepared:
            obj_xml = _format_object_model_xml(
                item["mesh_obj_id"],
                item["local_mesh"],
                item["mesh_uuid"],
            )
            zf.writestr(item["file_path"].lstrip("/"), obj_xml)
        zf.writestr("Metadata/project_settings.config", project_settings_json)
        zf.writestr("Metadata/model_settings.config", model_settings_xml)
        zf.writestr("Metadata/slice_info.config", slice_info_xml)
        zf.writestr("Metadata/filament_sequence.json", filament_seq_json)
        zf.writestr("Metadata/plate_1.json", plate_json)


def validate_3mf(path: Path) -> ValidationResult:
    """Validiert ein optimiertes Bambu-Lab-P2S `.3mf`-Archiv auf Integrität, Geometrie und P2S-Profil."""
    errors: list[str] = []
    warnings: list[str] = []
    summary: dict[str, Any] = {}

    if not path.exists():
        return ValidationResult(valid=False, path=path, errors=[f"Datei existiert nicht: {path}"])

    if not zipfile.is_zipfile(path):
        return ValidationResult(valid=False, path=path, errors=[f"Keine gültige ZIP/3MF-Datei: {path}"])

    required_entries = [
        "[Content_Types].xml",
        "_rels/.rels",
        "3D/3dmodel.model",
        "Metadata/project_settings.config",
        "Metadata/model_settings.config",
    ]

    try:
        with zipfile.ZipFile(path, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                errors.append(f"Beschädigter ZIP-Eintrag: {bad_member}")

            names = set(zf.namelist())
            for req in required_entries:
                if req not in names:
                    errors.append(f"Pflichtdatei fehlt im 3MF-Archiv: {req}")

            # XML-Dateien auf Wohlgeformtheit prüfen
            for name in names:
                if name.endswith((".xml", ".rels", ".model")) or name == "Metadata/model_settings.config":
                    try:
                        ET.fromstring(zf.read(name))
                    except ET.ParseError as exc:
                        errors.append(f"Ungültiges XML in {name}: {exc}")

            # P2S project_settings.config prüfen
            if "Metadata/project_settings.config" in names:
                try:
                    settings = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    errors.append(f"Ungültiges JSON in Metadata/project_settings.config: {exc}")
                    settings = {}

                if settings:
                    printer_model = settings.get("printer_model")
                    if printer_model != P2S_PRINTER_MODEL:
                        errors.append(
                            f"Unerwartetes printer_model: {printer_model!r} (erwartet: {P2S_PRINTER_MODEL!r})"
                        )
                    printer_id = settings.get("printer_settings_id")
                    if printer_id != P2S_PRINTER_SETTINGS_ID:
                        errors.append(
                            f"Unerwartete printer_settings_id: {printer_id!r} (erwartet: {P2S_PRINTER_SETTINGS_ID!r})"
                        )
                    if settings.get("printable_area") != ["0x0", "256x0", "256x256", "0x256"]:
                        errors.append(f"Unerwartete printable_area: {settings.get('printable_area')!r}")
                    if str(settings.get("printable_height")) != str(int(P2S_BUILD_VOLUME_MM[2])):
                        errors.append(f"Unerwartete printable_height: {settings.get('printable_height')!r}")

                    summary["printer_model"] = printer_model
                    summary["printer_settings_id"] = printer_id
                    summary["filament_type"] = settings.get("filament_type")
                    summary["layer_height"] = settings.get("layer_height")
                    summary["wall_loops"] = settings.get("wall_loops")
                    summary["sparse_infill_density"] = settings.get("sparse_infill_density")
                    summary["enable_support"] = settings.get("enable_support")
    except zipfile.BadZipFile as exc:
        errors.append(f"Beschädigtes ZIP-Archiv: {exc}")

    # Geometrie zurücklesen und prüfen
    if not errors:
        try:
            loaded = load_model(path)
            total_faces = sum(len(p.mesh.faces) for p in loaded.parts)
            total_vertices = sum(len(p.mesh.vertices) for p in loaded.parts)
            summary["part_count"] = len(loaded.parts)
            summary["total_faces"] = total_faces
            summary["total_vertices"] = total_vertices
            if total_faces == 0:
                errors.append("3MF enthält keine Dreiecke.")
            for p in loaded.parts:
                ext = p.mesh.extents
                if any(ext[i] > P2S_BUILD_VOLUME_MM[i] + 1e-3 for i in range(3)):
                    warnings.append(
                        f"Teil '{p.name}' überschreitet den P2S-Bauraum: "
                        f"{ext[0]:.1f} × {ext[1]:.1f} × {ext[2]:.1f} mm"
                    )
                if not p.mesh.is_watertight:
                    warnings.append(f"Teil '{p.name}' ist nicht vollständig wasserdicht.")
        except Exception as exc:
            errors.append(f"Mesh-Geometrie konnte nicht geladen werden: {exc}")

    return ValidationResult(
        valid=len(errors) == 0,
        path=path,
        errors=errors,
        warnings=warnings,
        summary=summary,
    )
