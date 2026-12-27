#!/usr/bin/env python3
"""Patch Sprinter_907_Staufach_P2S_ABS_optimiert.3mf into a tuned P2S ABS v2 variant.

Reads the original 3MF archive without modifying it and writes a new tuned 3MF
archive with P2S ABS thermal, cooling, shrinkage, speed, structural, and
metadata overrides properly registered in `different_settings_to_system`.
"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = REPO_ROOT / "models" / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf"
DEFAULT_OUTPUT = REPO_ROOT / "models" / "Sprinter_907_Staufach_P2S_ABS_optimiert_v2.3mf"

PROJECT_SETTINGS_ENTRY = "Metadata/project_settings.config"
MODEL_METADATA_ENTRY = "3D/3dmodel.model"

NEW_PROFILE_TITLE = "0.2mm layer, 3 walls, 20% infill, P2S ABS tuned"

# Filament overrides (registered in different_settings_to_system[2])
FILAMENT_OVERRIDES: dict[str, str] = {
    # Plate temperatures
    "textured_plate_temp": "100",
    "textured_plate_temp_initial_layer": "100",
    "hot_plate_temp": "100",
    "hot_plate_temp_initial_layer": "100",
    "eng_plate_temp": "100",
    "eng_plate_temp_initial_layer": "100",
    # Cooling and shrinkage matching reference P2S ABS PERFEKT profile
    "fan_min_speed": "0",
    "fan_max_speed": "20",
    "overhang_fan_speed": "35",
    "overhang_fan_threshold": "50%",
    "close_fan_the_first_x_layers": "4",
    "no_slow_down_for_cooling_on_outwalls": "1",
    "filament_shrink": "99.5%",
    "filament_scarf_seam_type": "contour",
}

# Process overrides (registered in different_settings_to_system[0])
PROCESS_OVERRIDES: dict[str, str] = {
    "outer_wall_speed": "75",
    "inner_wall_speed": "140",
    "default_acceleration": "6000",
    "enable_arc_fitting": "1",
    "sparse_infill_density": "20%",
    "brim_width": "8",
}

PROFILE_TITLE_PATTERN = re.compile(
    r'(<metadata\s+name="ProfileTitle">)(.*?)(</metadata>)',
    re.DOTALL,
)


def set_config_value(config: dict, key: str, value: str) -> None:
    """Set a config key while preserving list length for array-typed settings."""
    existing = config.get(key)
    if isinstance(existing, list):
        length = max(len(existing), 1)
        config[key] = [value] * length
    else:
        config[key] = value


def merge_override_keys(existing_csv: str, new_keys: list[str]) -> str:
    """Merge semicolon-separated override key names in sorted canonical order."""
    keys = {k.strip() for k in existing_csv.split(";") if k.strip()}
    keys.update(new_keys)
    return ";".join(sorted(keys))


def patch_project_settings(raw_bytes: bytes) -> bytes:
    """Apply P2S ABS overrides to Metadata/project_settings.config."""
    config = json.loads(raw_bytes.decode("utf-8"))

    for key, value in FILAMENT_OVERRIDES.items():
        set_config_value(config, key, value)

    for key, value in PROCESS_OVERRIDES.items():
        set_config_value(config, key, value)

    diff = config.get("different_settings_to_system")
    if not isinstance(diff, list) or len(diff) < 3:
        raise ValueError(
            "Expected different_settings_to_system to be a list with at least 3 elements"
        )

    diff[0] = merge_override_keys(diff[0], list(PROCESS_OVERRIDES.keys()))
    diff[2] = merge_override_keys(diff[2], list(FILAMENT_OVERRIDES.keys()))
    config["different_settings_to_system"] = diff

    formatted = json.dumps(config, indent=4, ensure_ascii=False) + "\n"
    if b"\r\n" in raw_bytes:
        formatted = formatted.replace("\n", "\r\n")
    return formatted.encode("utf-8")


def patch_model_metadata(raw_bytes: bytes, new_title: str = NEW_PROFILE_TITLE) -> bytes:
    """Update ProfileTitle in 3D/3dmodel.model while preserving XML formatting."""
    xml_text = raw_bytes.decode("utf-8")

    escaped_title = xml_escape(new_title)
    updated_text, count = PROFILE_TITLE_PATTERN.subn(
        rf"\g<1>{escaped_title}\g<3>",
        xml_text,
        count=1,
    )
    if count != 1:
        raise ValueError('Could not locate <metadata name="ProfileTitle"> in 3D/3dmodel.model')

    # Validate the resulting XML is well-formed and contains the updated title.
    root = ET.fromstring(updated_text)
    found_title = None
    for elem in root.iter():
        if elem.tag.endswith("metadata") and elem.attrib.get("name") == "ProfileTitle":
            found_title = elem.text
            break
    if found_title != new_title:
        raise ValueError(
            f"ProfileTitle verification failed: expected {new_title!r}, got {found_title!r}"
        )

    return updated_text.encode("utf-8")


def clone_zip_info(src_info: zipfile.ZipInfo) -> zipfile.ZipInfo:
    """Create a fresh ZipInfo preserving filename, timestamp, compression, and attrs."""
    dst_info = zipfile.ZipInfo(filename=src_info.filename, date_time=src_info.date_time)
    dst_info.compress_type = src_info.compress_type
    dst_info.external_attr = src_info.external_attr
    dst_info.comment = src_info.comment
    dst_info.extra = src_info.extra
    dst_info.create_system = src_info.create_system
    return dst_info


def patch_3mf(source: Path = DEFAULT_SOURCE, output: Path = DEFAULT_OUTPUT) -> Path:
    """Generate the patched P2S ABS 3MF archive without modifying the source file."""
    source_resolved = source.resolve()
    output_resolved = output.resolve()
    if source_resolved == output_resolved:
        raise ValueError("Output path must differ from source path to preserve original model")
    if not source_resolved.is_file():
        raise FileNotFoundError(f"Source 3MF not found: {source_resolved}")

    output_resolved.parent.mkdir(parents=True, exist_ok=True)

    seen_settings = False
    seen_model = False

    with zipfile.ZipFile(source_resolved, "r") as src_zip:
        with zipfile.ZipFile(output_resolved, "w") as dst_zip:
            for info in src_zip.infolist():
                data = src_zip.read(info.filename)
                if info.filename == PROJECT_SETTINGS_ENTRY:
                    data = patch_project_settings(data)
                    seen_settings = True
                elif info.filename == MODEL_METADATA_ENTRY:
                    data = patch_model_metadata(data)
                    seen_model = True

                dst_info = clone_zip_info(info)
                dst_zip.writestr(dst_info, data, compress_type=info.compress_type)

    if not seen_settings:
        raise ValueError(f"Missing required entry {PROJECT_SETTINGS_ENTRY} in {source_resolved}")
    if not seen_model:
        raise ValueError(f"Missing required entry {MODEL_METADATA_ENTRY} in {source_resolved}")

    return output_resolved


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Patch Staufach 3MF into tuned P2S ABS v2 variant."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help=f"Source 3MF path (default: {DEFAULT_SOURCE})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output 3MF path (default: {DEFAULT_OUTPUT})",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_path = patch_3mf(args.source, args.output)
    print(f"Wrote tuned P2S ABS 3MF: {out_path}")


if __name__ == "__main__":
    main()
