"""Orchestrates DFM analysis across files and evaluates configured thresholds."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import load_config, resolve_profile_for_model
from .geometry import (
    check_metadata_part_count,
    compute_bounding_box,
    compute_integrity,
    compute_overhangs,
    compute_plate_clearance,
    estimate_wall_thickness,
    evaluate_orientations,
)
from .models import (
    AnalysisReport,
    FileReport,
    Finding,
    PartReport,
    PlateSettings,
)
from .parsers import parse_model_file

SUPPORTED_EXTENSIONS = {".3mf", ".stl"}
STATUS_RANK = {"PASS": 0, "WARN": 1, "FAIL": 2}


def _worst_status(statuses: list[str]) -> str:
    if not statuses:
        return "PASS"
    return max(statuses, key=lambda s: STATUS_RANK.get(s, 0))


def _relative_display_path(file_path: Path, base_dir: Path) -> str:
    try:
        return file_path.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        return file_path.name


def discover_model_files(target: str | Path) -> list[Path]:
    """Deterministically discover all .3mf and .stl files under a file or directory."""
    path = Path(target)
    if not path.exists():
        raise FileNotFoundError(f"Target path does not exist: {path}")
    if path.is_file():
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported file type: {path}")
        return [path]
    found = [
        p
        for p in path.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    found.sort(key=lambda p: p.as_posix())
    return found


def _build_plate_settings(
    parsed_plate: PlateSettings | None, profile_cfg: dict[str, Any]
) -> PlateSettings:
    printer = profile_cfg.get("printer", {})
    if parsed_plate is not None:
        return parsed_plate
    return PlateSettings(
        printable_width_mm=float(printer.get("printable_width_mm", 256.0)),
        printable_depth_mm=float(printer.get("printable_depth_mm", 256.0)),
        printable_height_mm=float(printer.get("printable_height_mm", 256.0)),
        brim_width_mm=float(printer.get("default_brim_width_mm", 0.0)),
        brim_type="outer_only" if float(printer.get("default_brim_width_mm", 0.0)) > 0 else "no_brim",
        nozzle_diameter_mm=float(printer.get("nozzle_diameter_mm", 0.4)),
        filament_type=str(printer.get("material", "")),
        printer_model=str(printer.get("name", "Bambu Lab P2S")),
        source="config_defaults",
    )


def _check_upper_threshold(
    value: float,
    thresh: dict[str, Any] | None,
    code: str,
    label: str,
    unit: str,
) -> Finding | None:
    if not thresh:
        return None
    fail_lim = thresh.get("fail")
    warn_lim = thresh.get("warn")
    if fail_lim is not None and value > float(fail_lim):
        return Finding(
            severity="FAIL",
            code=code,
            message=f"{label} is {value}{unit}, exceeding fail threshold {fail_lim}{unit}.",
        )
    if warn_lim is not None and value > float(warn_lim):
        return Finding(
            severity="WARN",
            code=code,
            message=f"{label} is {value}{unit}, exceeding warning threshold {warn_lim}{unit}.",
        )
    return None


def _check_lower_threshold(
    value: float,
    thresh: dict[str, Any] | None,
    code: str,
    label: str,
    unit: str,
) -> Finding | None:
    if not thresh:
        return None
    fail_lim = thresh.get("fail")
    warn_lim = thresh.get("warn")
    if fail_lim is not None and value < float(fail_lim):
        return Finding(
            severity="FAIL",
            code=code,
            message=f"{label} is {value}{unit}, below fail threshold {fail_lim}{unit}.",
        )
    if warn_lim is not None and value < float(warn_lim):
        return Finding(
            severity="WARN",
            code=code,
            message=f"{label} is {value}{unit}, below warning threshold {warn_lim}{unit}.",
        )
    return None


def analyze_file(
    file_path: str | Path,
    config: dict[str, Any],
    profile_name: str | None = None,
    base_dir: Path | None = None,
) -> FileReport:
    """Analyze a single .3mf or .stl model file against configured DFM thresholds."""
    path = Path(file_path)
    rel_path = _relative_display_path(path, base_dir or Path.cwd())
    chosen_profile, profile_cfg = resolve_profile_for_model(
        config, rel_path, profile_name=profile_name
    )

    parsed = parse_model_file(path, display_path=rel_path)
    plate = _build_plate_settings(parsed.plate_settings, profile_cfg)

    analysis_cfg = profile_cfg.get("analysis", {})
    thresholds = profile_cfg.get("thresholds", {})

    bed_z_tol = float(analysis_cfg.get("bed_contact_z_tolerance_mm", 0.5))
    wall_samples = int(analysis_cfg.get("wall_thickness_samples", 300))
    wall_min_hit = float(analysis_cfg.get("wall_thickness_min_hit_mm", 0.05))
    orient_min_pct = float(analysis_cfg.get("orientation_improvement_min_pct", 1.0))

    part_reports: list[PartReport] = []
    for obj in parsed.objects:
        bbox = compute_bounding_box(obj.vertices)
        integrity = compute_integrity(obj.vertices, obj.triangles)
        overhangs = compute_overhangs(
            obj.vertices, obj.triangles, bed_contact_z_tolerance_mm=bed_z_tol
        )
        orientation = evaluate_orientations(
            obj.vertices,
            obj.triangles,
            total_area_mm2=integrity.surface_area_mm2,
            printable_height_mm=plate.printable_height_mm,
            bed_contact_z_tolerance_mm=bed_z_tol,
            improvement_min_pct=orient_min_pct,
        )
        wall = estimate_wall_thickness(
            obj.vertices,
            obj.triangles,
            sample_count=wall_samples,
            min_hit_mm=wall_min_hit,
        )
        clearance = compute_plate_clearance(obj, bbox, plate)

        findings: list[Finding] = []

        if thresholds.get("require_watertight", True) and not integrity.watertight:
            findings.append(
                Finding(
                    severity="FAIL",
                    code="NON_WATERTIGHT",
                    message=(
                        f"Mesh is not watertight (boundary_edges={integrity.boundary_edges}, "
                        f"non_manifold_edges={integrity.non_manifold_edges}, "
                        f"inconsistent_winding={integrity.inconsistent_winding_edges})."
                    ),
                )
            )
        if integrity.degenerate_triangles > 0:
            findings.append(
                Finding(
                    severity="WARN",
                    code="DEGENERATE_TRIANGLES",
                    message=f"Mesh contains {integrity.degenerate_triangles} degenerate triangle(s).",
                )
            )

        for f in (
            _check_upper_threshold(
                overhangs.overhang_45_pct,
                thresholds.get("overhang_45_pct"),
                "OVERHANG_45",
                "Overhang area (>45 deg)",
                "%",
            ),
            _check_upper_threshold(
                overhangs.overhang_60_pct,
                thresholds.get("overhang_60_pct"),
                "OVERHANG_60",
                "Overhang area (>60 deg)",
                "%",
            ),
            _check_upper_threshold(
                overhangs.horizontal_ceiling_area_mm2,
                thresholds.get("horizontal_ceiling_area_mm2"),
                "HORIZONTAL_CEILING",
                "Horizontal ceiling area",
                " mm2",
            ),
        ):
            if f is not None:
                findings.append(f)

        # Use p05 wall thickness (robust against single corner/fillet ray outliers)
        eff_wall = wall.p05_wall_thickness_mm
        if eff_wall is not None:
            wf = _check_lower_threshold(
                eff_wall,
                thresholds.get("min_wall_thickness_mm"),
                "THIN_WALL",
                "Estimated minimum wall thickness (p05)",
                " mm",
            )
            if wf is not None:
                findings.append(wf)

        if clearance.height_clearance_mm < 0.0:
            findings.append(
                Finding(
                    severity="FAIL",
                    code="HEIGHT_EXCEEDED",
                    message=(
                        f"Part height {bbox.size_z} mm exceeds printable height "
                        f"{plate.printable_height_mm} mm."
                    ),
                )
            )

        cf = _check_lower_threshold(
            clearance.min_xy_clearance_mm,
            thresholds.get("min_brim_clearance_mm"),
            "BRIM_CLEARANCE",
            "Minimum brimmed XY plate clearance",
            " mm",
        )
        if cf is not None:
            findings.append(cf)

        if (
            thresholds.get("warn_on_better_orientation", True)
            and orientation.better_orientation_available
        ):
            findings.append(
                Finding(
                    severity="WARN",
                    code="BETTER_ORIENTATION",
                    message=(
                        f"Candidate orientation '{orientation.best_orientation}' reduces "
                        f">45 deg overhangs by {orientation.overhang_45_reduction_pct}% "
                        f"(score {orientation.best_score} vs current {orientation.current_score})."
                    ),
                )
            )

        part_status = _worst_status([f.severity for f in findings])
        part_reports.append(
            PartReport(
                object_id=obj.object_id,
                name=obj.name,
                source_path=obj.source_path,
                status=part_status,
                bounding_box=bbox,
                integrity=integrity,
                overhangs=overhangs,
                orientation=orientation,
                wall_thickness=wall,
                clearance=clearance,
                findings=findings,
            )
        )

    file_findings: list[Finding] = []
    meta_check = check_metadata_part_count(
        parsed.metadata_title, parsed.metadata_description, len(part_reports)
    )
    if parsed.file_format == "3mf" and meta_check.mismatch:
        if thresholds.get("warn_on_metadata_part_mismatch", True):
            file_findings.append(
                Finding(
                    severity="WARN",
                    code="METADATA_PART_MISMATCH",
                    message=(
                        f"3MF metadata mentions '{meta_check.matched_hint}' "
                        f"(expected >= {meta_check.expected_min_parts} parts), "
                        f"but archive contains only {meta_check.actual_parts} build object(s)."
                    ),
                )
            )

    if not part_reports:
        file_findings.append(
            Finding(
                severity="FAIL",
                code="NO_MESH_OBJECTS",
                message="Model file contains no buildable mesh objects.",
            )
        )

    file_status = _worst_status(
        [f.severity for f in file_findings] + [p.status for p in part_reports]
    )

    return FileReport(
        path=rel_path,
        file_format=parsed.file_format,
        profile=chosen_profile,
        status=file_status,
        part_count=len(part_reports),
        plate_settings=plate,
        metadata_title=parsed.metadata_title,
        metadata_description=parsed.metadata_description,
        metadata_part_check=meta_check,
        findings=file_findings,
        parts=part_reports,
    )


def analyze_path(
    target: str | Path,
    config_path: str | Path | None = None,
    profile_name: str | None = None,
    base_dir: str | Path | None = None,
) -> AnalysisReport:
    """Analyze a file or directory of models and return a deterministic AnalysisReport."""
    from . import __version__

    config = load_config(config_path)
    default_profile = profile_name or str(config.get("default_profile", "p2s_abs"))
    base = Path(base_dir) if base_dir is not None else Path.cwd()

    model_files = discover_model_files(target)
    file_reports = [
        analyze_file(f, config=config, profile_name=profile_name, base_dir=base)
        for f in model_files
    ]

    all_parts = [p for fr in file_reports for p in fr.parts]
    fail_count = sum(1 for fr in file_reports if fr.status == "FAIL")
    warn_count = sum(1 for fr in file_reports if fr.status == "WARN")
    pass_count = sum(1 for fr in file_reports if fr.status == "PASS")
    overall_status = _worst_status([fr.status for fr in file_reports])

    return AnalysisReport(
        version=__version__,
        profile=default_profile,
        status=overall_status,
        file_count=len(file_reports),
        part_count=len(all_parts),
        fail_count=fail_count,
        warn_count=warn_count,
        pass_count=pass_count,
        files=file_reports,
    )
