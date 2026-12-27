"""Configuration loader and per-model threshold override resolver."""

from __future__ import annotations

import copy
import fnmatch
import json
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "default_profile": "p2s_abs",
    "profiles": {
        "p2s_abs": {
            "description": "Bambu Lab P2S (256x256x256 mm, 0.4 mm nozzle) with ABS filament",
            "printer": {
                "name": "Bambu Lab P2S",
                "material": "ABS",
                "printable_width_mm": 256.0,
                "printable_depth_mm": 256.0,
                "printable_height_mm": 256.0,
                "nozzle_diameter_mm": 0.4,
                "default_brim_width_mm": 0.0,
            },
            "analysis": {
                "bed_contact_z_tolerance_mm": 0.5,
                "wall_thickness_samples": 300,
                "wall_thickness_min_hit_mm": 0.05,
                "orientation_improvement_min_pct": 1.0,
            },
            "thresholds": {
                "overhang_45_pct": {"warn": 5.0, "fail": 10.0},
                "overhang_60_pct": {"warn": 3.0, "fail": 8.0},
                "horizontal_ceiling_area_mm2": {"warn": 500.0, "fail": 2500.0},
                "min_wall_thickness_mm": {"warn": 1.2, "fail": 0.8},
                "min_brim_clearance_mm": {"warn": 5.0, "fail": 2.0},
                "require_watertight": True,
                "warn_on_metadata_part_mismatch": True,
                "warn_on_better_orientation": True,
            },
        }
    },
    "model_overrides": {},
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = copy.deepcopy(val)
    return result


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load DFM configuration from a JSON file, merged with safe defaults."""
    if config_path is None:
        return copy.deepcopy(DEFAULT_CONFIG)
    path = Path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"DFM config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"DFM config must be a JSON object: {path}")
    return _deep_merge(DEFAULT_CONFIG, raw)


def resolve_profile_for_model(
    config: dict[str, Any],
    rel_model_path: str,
    profile_name: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Resolve effective profile settings for a model path, applying model_overrides."""
    profiles = config.get("profiles", {})
    chosen_profile = profile_name or config.get("default_profile", "p2s_abs")
    if chosen_profile not in profiles:
        available = ", ".join(sorted(profiles.keys()))
        raise ValueError(
            f"Unknown DFM profile '{chosen_profile}'. Available profiles: {available}"
        )

    effective = copy.deepcopy(profiles[chosen_profile])
    overrides = config.get("model_overrides", {}) or {}
    norm_path = rel_model_path.replace("\\", "/")
    basename = Path(norm_path).name

    for pattern, override_cfg in overrides.items():
        if not isinstance(override_cfg, dict):
            continue
        norm_pat = pattern.replace("\\", "/")
        if (
            norm_path == norm_pat
            or basename == norm_pat
            or fnmatch.fnmatch(norm_path, norm_pat)
            or fnmatch.fnmatch(basename, norm_pat)
        ):
            if "profile" in override_cfg and override_cfg["profile"] in profiles:
                chosen_profile = override_cfg["profile"]
                effective = copy.deepcopy(profiles[chosen_profile])
            merged_override = {k: v for k, v in override_cfg.items() if k != "profile"}
            effective = _deep_merge(effective, merged_override)

    return chosen_profile, effective
