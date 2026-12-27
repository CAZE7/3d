"""Hauptpipeline zur automatisierten Bambu Lab P2S 3D-Druck-Optimierung."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .mesh_analyzer import MeshAnalysisResult, analyze_and_repair_mesh
from .profiles import (
    MATERIAL_PRESETS,
    P2S_BED_CENTER_XY,
    QUALITY_PROFILES,
    build_project_settings,
)
from .threemf_io import (
    LoadedModelPart,
    ValidationResult,
    load_model,
    validate_3mf,
    write_p2s_3mf,
)

SUPPORTED_EXTENSIONS = {".stl", ".3mf"}
OPTIMIZED_PATTERN = re.compile(r"_optimiert(\b|[ _-]).*\.3mf$", re.IGNORECASE)


@dataclass
class OptimizationResult:
    input_path: Path
    output_path: Path | None
    material: str
    quality: str
    skipped: bool = False
    skip_reason: str = ""
    part_names: list[str] = field(default_factory=list)
    part_analyses: list[MeshAnalysisResult] = field(default_factory=list)
    combined_extents_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    project_settings: dict[str, Any] = field(default_factory=dict)
    source_metadata: dict[str, str] = field(default_factory=dict)
    validation: ValidationResult | None = None


def is_already_optimized(path: Path) -> bool:
    """Erkennt bereits optimierte Ausgabedateien (z. B. `*_optimiert.3mf`, `*_optimiert PERFEKT.3mf`)."""
    return bool(OPTIMIZED_PATTERN.search(path.name))


def compute_output_path(
    input_path: Path,
    *,
    material: str = "ABS",
    quality: str = "industrial",
    output_dir: Path | None = None,
    explicit_output: Path | None = None,
) -> Path:
    """Berechnet den sicheren Ausgabepfad ohne jemals die Originaldatei zu überschreiben."""
    if explicit_output is not None:
        out = explicit_output
    else:
        mat = material.upper()
        qual = quality.lower()
        if qual == "industrial":
            filename = f"{input_path.stem}_P2S_{mat}_optimiert.3mf"
        else:
            filename = f"{input_path.stem}_P2S_{mat}_{qual}_optimiert.3mf"
        target_dir = output_dir if output_dir is not None else input_path.parent
        out = target_dir / filename

    if out.resolve() == input_path.resolve():
        raise ValueError(
            f"Ausgabepfad darf niemals identisch mit der Originaldatei sein: {input_path}"
        )
    return out


def discover_input_files(target: Path) -> list[Path]:
    """Findet alle `.stl`- und `.3mf`-Dateien unterhalb eines Pfads (rekursiv)."""
    if target.is_file():
        return [target]
    if not target.is_dir():
        raise FileNotFoundError(f"Pfad existiert nicht: {target}")

    found: list[Path] = []
    for p in sorted(target.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
            found.append(p)
    return found


def optimize_file(
    input_path: Path,
    *,
    material: str = "ABS",
    quality: str = "industrial",
    output_dir: Path | None = None,
    explicit_output: Path | None = None,
    auto_orient: bool = False,
    supports: str = "auto",
    dry_run: bool = False,
    force: bool = False,
    skip_optimized: bool = True,
) -> OptimizationResult:
    """Optimiert eine einzelne `.stl`- oder `.3mf`-Datei für den Bambu Lab P2S."""
    material_key = material.upper()
    quality_key = quality.lower()

    if material_key not in MATERIAL_PRESETS:
        raise ValueError(f"Unbekanntes Material: {material}")
    if quality_key not in QUALITY_PROFILES:
        raise ValueError(f"Unbekanntes Qualitätsprofil: {quality}")
    if supports not in {"auto", "on", "off"}:
        raise ValueError(f"Ungültiger Support-Modus '{supports}' (erlaubt: auto, on, off)")

    if input_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return OptimizationResult(
            input_path=input_path,
            output_path=None,
            material=material_key,
            quality=quality_key,
            skipped=True,
            skip_reason=f"Nicht unterstütztes Format ({input_path.suffix})",
        )

    if skip_optimized and is_already_optimized(input_path):
        return OptimizationResult(
            input_path=input_path,
            output_path=None,
            material=material_key,
            quality=quality_key,
            skipped=True,
            skip_reason="Bereits optimierte P2S-Datei (*_optimiert*.3mf)",
        )

    output_path = compute_output_path(
        input_path,
        material=material_key,
        quality=quality_key,
        output_dir=output_dir,
        explicit_output=explicit_output,
    )

    if not dry_run and not force and output_path.exists():
        return OptimizationResult(
            input_path=input_path,
            output_path=output_path,
            material=material_key,
            quality=quality_key,
            skipped=True,
            skip_reason=f"Ziel existiert bereits ({output_path.name}); --force zum Neu-Erzeugen",
        )

    loaded = load_model(input_path)
    brim_width = (
        MATERIAL_PRESETS[material_key].default_brim_width_mm
        if material_key in {"PETG", "PLA"}
        else float(QUALITY_PROFILES[quality_key].overrides.get("brim_width", "8"))
    )

    multi_part = len(loaded.parts) > 1
    analyses: list[MeshAnalysisResult] = []
    repaired_parts: list[LoadedModelPart] = []

    for part in loaded.parts:
        analysis = analyze_and_repair_mesh(
            part.mesh,
            auto_orient=auto_orient,
            brim_width_mm=brim_width,
            center_on_bed=not multi_part,
        )
        analyses.append(analysis)
        repaired_parts.append(LoadedModelPart(name=part.name, mesh=analysis.mesh))

    # Bei Mehrteil-3MFs: relative XY-Anordnung beibehalten und die Gesamtgruppe auf (128, 128) zentrieren
    if multi_part:
        min_xy = np.min([p.mesh.bounds[0][:2] for p in repaired_parts], axis=0)
        max_xy = np.max([p.mesh.bounds[1][:2] for p in repaired_parts], axis=0)
        group_center_xy = (min_xy + max_xy) / 2.0
        shift_x = P2S_BED_CENTER_XY[0] - float(group_center_xy[0])
        shift_y = P2S_BED_CENTER_XY[1] - float(group_center_xy[1])
        if abs(shift_x) > 1e-4 or abs(shift_y) > 1e-4:
            for p in repaired_parts:
                p.mesh.apply_translation([shift_x, shift_y, 0.0])

    # Gesamtabmessungen berechnen
    all_min = np.min([p.mesh.bounds[0] for p in repaired_parts], axis=0)
    all_max = np.max([p.mesh.bounds[1] for p in repaired_parts], axis=0)
    combined_extents = (
        float(all_max[0] - all_min[0]),
        float(all_max[1] - all_min[1]),
        float(all_max[2] - all_min[2]),
    )

    if supports == "on":
        enable_support = True
    elif supports == "off":
        enable_support = False
    else:
        enable_support = any(a.diagnostics.support_recommended for a in analyses)

    project_settings = build_project_settings(
        material=material_key,
        quality=quality_key,
        enable_support=enable_support,
    )

    validation: ValidationResult | None = None
    if not dry_run:
        write_p2s_3mf(
            output_path,
            repaired_parts,
            project_settings,
            source_metadata=loaded.metadata,
            source_filename=input_path.name,
        )
        validation = validate_3mf(output_path)

    return OptimizationResult(
        input_path=input_path,
        output_path=None if dry_run else output_path,
        material=material_key,
        quality=quality_key,
        skipped=False,
        part_names=[p.name for p in repaired_parts],
        part_analyses=analyses,
        combined_extents_mm=combined_extents,
        project_settings=project_settings,
        source_metadata=loaded.metadata,
        validation=validation,
    )


def optimize_path(
    target: Path,
    *,
    material: str = "ABS",
    quality: str = "industrial",
    output_dir: Path | None = None,
    explicit_output: Path | None = None,
    auto_orient: bool = False,
    supports: str = "auto",
    dry_run: bool = False,
    force: bool = False,
) -> list[OptimizationResult]:
    """Optimiert eine einzelne Datei oder rekursiv alle Modelle in einem Verzeichnis."""
    files = discover_input_files(target)
    if explicit_output is not None and len(files) > 1:
        raise ValueError("--output kann nur für eine einzelne Eingabedatei verwendet werden.")

    results: list[OptimizationResult] = []
    for f in files:
        res = optimize_file(
            f,
            material=material,
            quality=quality,
            output_dir=output_dir,
            explicit_output=explicit_output if len(files) == 1 else None,
            auto_orient=auto_orient,
            supports=supports,
            dry_run=dry_run,
            force=force,
            skip_optimized=True,
        )
        results.append(res)
    return results
