"""Non-destructive STL to Bambu Lab P2S ABS 3MF packager."""

from __future__ import annotations

import datetime as dt
import json
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional
from xml.sax.saxutils import escape

from .mesh_validator import P2S_BUILD_VOLUME_MM, load_stl

DEFAULT_PROFILE_PATH = (
    Path(__file__).resolve().parents[2] / "profiles" / "bambu_p2s_abs_v1.json"
)


@dataclass
class BuildResult:
    """Summary of a generated Bambu Lab P2S ABS 3MF archive."""

    input_stl: Path
    output_3mf: Path
    profile_path: Path
    vertex_count: int
    triangle_count: int
    dimensions_mm: tuple[float, float, float]


def _default_output_path(input_stl: Path) -> Path:
    return input_stl.with_name(f"{input_stl.stem}_P2S_ABS.3mf")


def _build_content_types_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        ' <Default Extension="png" ContentType="image/png"/>\n'
        ' <Default Extension="gcode" ContentType="text/x.gcode"/>\n'
        "</Types>\n"
    )


def _build_root_rels_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        "</Relationships>\n"
    )


def _build_model_rels_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        ' <Relationship Target="/3D/Objects/object_1.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        "</Relationships>\n"
    )


def _build_object_model_xml(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
    part_uuid: str,
) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">',
        " <resources>",
        f'  <object id="1" p:UUID="{part_uuid}" type="model">',
        "   <mesh>",
        "    <vertices>",
    ]
    for x, y, z in vertices:
        lines.append(f'     <vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>')
    lines.append("    </vertices>")
    lines.append("    <triangles>")
    for v1, v2, v3 in triangles:
        lines.append(f'     <triangle v1="{v1}" v2="{v2}" v3="{v3}"/>')
    lines.extend(
        [
            "    </triangles>",
            "   </mesh>",
            "  </object>",
            " </resources>",
            " <build/>",
            "</model>",
        ]
    )
    return "\n".join(lines) + "\n"


def _build_root_model_xml(
    source_name: str,
    tx: float,
    ty: float,
    tz: float,
    obj_uuid: str,
    comp_uuid: str,
    build_uuid: str,
    item_uuid: str,
    profile_version: str,
) -> str:
    today = dt.date.today().isoformat()
    safe_title = escape(source_name)
    safe_profile = escape(profile_version)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
        'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" '
        'requiredextensions="p">\n'
        ' <metadata name="Application">BambuStudio-02.09.02.65</metadata>\n'
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
        f' <metadata name="CreationDate">{today}</metadata>\n'
        f' <metadata name="Title">{safe_title}</metadata>\n'
        f' <metadata name="Description">Packaged for Bambu Lab P2S ABS ({safe_profile}) from {safe_title}</metadata>\n'
        " <resources>\n"
        f'  <object id="2" p:UUID="{obj_uuid}" type="model">\n'
        "   <components>\n"
        f'    <component p:path="/3D/Objects/object_1.model" objectid="1" '
        f'p:UUID="{comp_uuid}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
        "   </components>\n"
        "  </object>\n"
        " </resources>\n"
        f' <build p:UUID="{build_uuid}">\n'
        f'  <item objectid="2" p:UUID="{item_uuid}" '
        f'transform="1 0 0 0 1 0 0 0 1 {tx:.6f} {ty:.6f} {tz:.6f}" printable="1"/>\n'
        " </build>\n"
        "</model>\n"
    )


def _build_model_settings_xml(
    part_name: str,
    source_file: str,
    face_count: int,
    part_uuid: str,
) -> str:
    safe_part = escape(part_name)
    safe_source = escape(source_file)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        '  <object id="2">\n'
        f'    <metadata key="name" value="{safe_part}"/>\n'
        '    <metadata key="extruder" value="1"/>\n'
        f'    <metadata face_count="{face_count}"/>\n'
        f'    <part id="1" subtype="normal_part" uuid="{part_uuid}">\n'
        f'      <metadata key="name" value="{safe_part}"/>\n'
        '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
        f'      <metadata key="source_file" value="{safe_source}"/>\n'
        '      <metadata key="source_object_id" value="1"/>\n'
        '      <metadata key="source_volume_id" value="0"/>\n'
        f'      <mesh_stat face_count="{face_count}" edges_fixed="0" degenerate_facets="0" '
        'facets_removed="0" facets_reversed="0" backwards_edges="0"/>\n'
        "    </part>\n"
        "  </object>\n"
        "  <plate>\n"
        '    <metadata key="plater_id" value="1"/>\n'
        '    <metadata key="plater_name" value="P2S ABS Plate 1"/>\n'
        '    <metadata key="locked" value="false"/>\n'
        "    <model_instance>\n"
        '      <metadata key="object_id" value="2"/>\n'
        '      <metadata key="instance_id" value="0"/>\n'
        '      <metadata key="identify_id" value="101"/>\n'
        "    </model_instance>\n"
        "  </plate>\n"
        "</config>\n"
    )


def _build_slice_info_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        "  <header>\n"
        '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n'
        '    <header_item key="X-BBL-Client-Version" value="02.09.02.65"/>\n'
        "  </header>\n"
        "</config>\n"
    )


def build_p2s_3mf(
    input_stl: Path,
    output_3mf: Optional[Path] = None,
    profile_path: Optional[Path] = None,
    overwrite: bool = False,
) -> BuildResult:
    """Wrap an input STL mesh with the canonical Bambu Lab P2S ABS profile into a new 3MF file.

    Strictly non-destructive: the source STL file is opened read-only and never modified.
    """
    src = Path(input_stl)
    if not src.is_file():
        raise FileNotFoundError(f"Input STL file does not exist: {src}")
    if src.suffix.lower() != ".stl":
        raise ValueError(f"Expected an .stl input file, got: {src.name!r}")

    dst = Path(output_3mf) if output_3mf is not None else _default_output_path(src)
    if dst.resolve() == src.resolve():
        raise ValueError("Output path must not be the same as the input STL path.")
    if dst.exists() and not overwrite:
        raise FileExistsError(
            f"Output file {dst} already exists. Pass overwrite=True (--force) to replace it."
        )

    prof_path = Path(profile_path) if profile_path is not None else DEFAULT_PROFILE_PATH
    profile_data: Dict[str, Any] = json.loads(prof_path.read_text(encoding="utf-8"))
    profile_version = str(profile_data.get("profile_template_version", "bambu_p2s_abs_v1"))

    mesh = load_stl(src)
    if not mesh.vertices or not mesh.triangles:
        raise ValueError(f"Input STL {src} contains no geometry.")

    xs = [v[0] for v in mesh.vertices]
    ys = [v[1] for v in mesh.vertices]
    zs = [v[2] for v in mesh.vertices]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    dims = (round(max_x - min_x, 3), round(max_y - min_y, 3), round(max_z - min_z, 3))

    # Center local mesh coordinates around (0, 0) in XY with Z_min = 0, then place on P2S bed center
    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0
    centered_verts = [(x - cx, y - cy, z - min_z) for (x, y, z) in mesh.vertices]
    bed_cx = P2S_BUILD_VOLUME_MM[0] / 2.0
    bed_cy = P2S_BUILD_VOLUME_MM[1] / 2.0

    part_uuid = str(uuid.uuid4())
    obj_uuid = str(uuid.uuid4())
    comp_uuid = str(uuid.uuid4())
    build_uuid = str(uuid.uuid4())
    item_uuid = str(uuid.uuid4())

    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _build_content_types_xml())
        zf.writestr("_rels/.rels", _build_root_rels_xml())
        zf.writestr("3D/_rels/3dmodel.model.rels", _build_model_rels_xml())
        zf.writestr(
            "3D/Objects/object_1.model",
            _build_object_model_xml(centered_verts, mesh.triangles, part_uuid=part_uuid),
        )
        zf.writestr(
            "3D/3dmodel.model",
            _build_root_model_xml(
                source_name=src.stem,
                tx=bed_cx,
                ty=bed_cy,
                tz=0.0,
                obj_uuid=obj_uuid,
                comp_uuid=comp_uuid,
                build_uuid=build_uuid,
                item_uuid=item_uuid,
                profile_version=profile_version,
            ),
        )
        zf.writestr(
            "Metadata/project_settings.config",
            json.dumps(profile_data, indent=2, sort_keys=True) + "\n",
        )
        zf.writestr(
            "Metadata/model_settings.config",
            _build_model_settings_xml(
                part_name=src.stem,
                source_file=src.name,
                face_count=len(mesh.triangles),
                part_uuid=part_uuid,
            ),
        )
        zf.writestr("Metadata/slice_info.config", _build_slice_info_xml())

    return BuildResult(
        input_stl=src,
        output_3mf=dst,
        profile_path=prof_path,
        vertex_count=len(centered_verts),
        triangle_count=len(mesh.triangles),
        dimensions_mm=dims,
    )
