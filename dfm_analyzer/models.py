"""Data models for DFM geometry analysis."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

Vec3 = tuple[float, float, float]
Tri = tuple[int, int, int]


@dataclass
class PlateSettings:
    printable_width_mm: float = 256.0
    printable_depth_mm: float = 256.0
    printable_height_mm: float = 256.0
    brim_width_mm: float = 0.0
    brim_type: str = "no_brim"
    nozzle_diameter_mm: float = 0.4
    filament_type: str = ""
    printer_model: str = ""
    source: str = "config_defaults"


@dataclass
class MeshObject:
    object_id: str
    name: str
    source_path: str
    vertices: list[Vec3]
    triangles: list[Tri]
    plate_id: int = 1
    placement_source: str = "3mf_build_plate"


@dataclass
class ParsedModelFile:
    path: str
    file_format: str
    objects: list[MeshObject]
    plate_settings: PlateSettings | None = None
    metadata_title: str = ""
    metadata_description: str = ""
    raw_metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class BoundingBox:
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    min_z: float
    max_z: float
    size_x: float
    size_y: float
    size_z: float


@dataclass
class IntegrityMetrics:
    vertex_count: int
    triangle_count: int
    watertight: bool
    boundary_edges: int
    non_manifold_edges: int
    inconsistent_winding_edges: int
    degenerate_triangles: int
    surface_area_mm2: float
    volume_mm3: float


@dataclass
class OverhangMetrics:
    overhang_45_area_mm2: float
    overhang_45_pct: float
    overhang_60_area_mm2: float
    overhang_60_pct: float
    horizontal_ceiling_area_mm2: float
    bed_contact_area_mm2: float


@dataclass
class OrientationCandidate:
    name: str
    overhang_45_area_mm2: float
    overhang_45_pct: float
    overhang_60_area_mm2: float
    overhang_60_pct: float
    horizontal_ceiling_area_mm2: float
    bed_contact_area_mm2: float
    size_z_mm: float
    fits_height: bool
    score: float


@dataclass
class OrientationReport:
    current_score: float
    best_orientation: str
    best_score: float
    better_orientation_available: bool
    overhang_45_reduction_pct: float
    flip_x_180: OrientationCandidate | None
    candidates: list[OrientationCandidate] = field(default_factory=list)


@dataclass
class WallThicknessMetrics:
    min_wall_thickness_mm: float | None
    p05_wall_thickness_mm: float | None
    median_wall_thickness_mm: float | None
    sample_count: int
    valid_hits: int


@dataclass
class ClearanceMetrics:
    plate_id: int
    placement_source: str
    plate_width_mm: float
    plate_depth_mm: float
    plate_height_mm: float
    brim_width_mm: float
    brim_active: bool
    part_x_range_mm: tuple[float, float]
    part_y_range_mm: tuple[float, float]
    brimmed_x_range_mm: tuple[float, float]
    brimmed_y_range_mm: tuple[float, float]
    left_clearance_mm: float
    right_clearance_mm: float
    front_clearance_mm: float
    back_clearance_mm: float
    min_xy_clearance_mm: float
    height_clearance_mm: float


@dataclass
class Finding:
    severity: str  # "PASS", "WARN", "FAIL"
    code: str
    message: str


@dataclass
class PartReport:
    object_id: str
    name: str
    source_path: str
    status: str  # "PASS", "WARN", "FAIL"
    bounding_box: BoundingBox
    integrity: IntegrityMetrics
    overhangs: OverhangMetrics
    orientation: OrientationReport
    wall_thickness: WallThicknessMetrics
    clearance: ClearanceMetrics
    findings: list[Finding] = field(default_factory=list)


@dataclass
class MetadataPartCheck:
    expected_min_parts: int | None
    actual_parts: int
    matched_hint: str
    mismatch: bool


@dataclass
class FileReport:
    path: str
    file_format: str
    profile: str
    status: str  # "PASS", "WARN", "FAIL"
    part_count: int
    plate_settings: PlateSettings
    metadata_title: str
    metadata_description: str
    metadata_part_check: MetadataPartCheck
    findings: list[Finding] = field(default_factory=list)
    parts: list[PartReport] = field(default_factory=list)


@dataclass
class AnalysisReport:
    version: str
    profile: str
    status: str  # "PASS", "WARN", "FAIL"
    file_count: int
    part_count: int
    fail_count: int
    warn_count: int
    pass_count: int
    files: list[FileReport] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
