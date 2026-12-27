"""Bambu Lab P2S ABS 3MF profile validator."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .safety import open_safe_zip, read_safe_zip_member

PROJECT_SETTINGS_MEMBER = "Metadata/project_settings.config"

# Canonical Bambu Lab P2S ABS profile targets
EXPECTED_PRINTER_MODEL = "Bambu Lab P2S"
MIN_TEXTURED_PLATE_TEMP_C = 95.0
MAX_TEXTURED_PLATE_TEMP_C = 115.0
MAX_FAN_MAX_SPEED_PCT = 30.0
MAX_OVERHANG_FAN_SPEED_PCT = 50.0
MIN_FILAMENT_SHRINK_PCT = 98.5
MAX_FILAMENT_SHRINK_PCT = 99.8
MIN_WALL_LOOPS = 3
MIN_SPARSE_INFILL_DENSITY_PCT = 20.0


@dataclass
class ProfileCheck:
    """Single key validation outcome inside Metadata/project_settings.config."""

    key: str
    passed: bool
    actual: Any
    expected: str
    message: str


@dataclass
class ProfileValidationResult:
    """Validation result for a 3MF archive's Bambu Lab P2S ABS profile."""

    path: Path
    passed: bool
    checks: List[ProfileCheck] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    raw_settings_present: bool = False


def _first_scalar(value: Any) -> Any:
    """Extract the primary scalar from Bambu Studio string/list config values."""
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _parse_number(value: Any) -> Optional[float]:
    scalar = _first_scalar(value)
    if scalar is None:
        return None
    if isinstance(scalar, (int, float)):
        return float(scalar)
    text = str(scalar).strip()
    if text.endswith("%"):
        text = text[:-1].strip()
    try:
        return float(text)
    except ValueError:
        return None


def validate_profile_dict(
    settings: Dict[str, Any],
    path: Path,
) -> ProfileValidationResult:
    """Validate an already-parsed project_settings.config dictionary against P2S ABS rules."""
    checks: List[ProfileCheck] = []
    errors: List[str] = []
    warnings: List[str] = []

    def record(key: str, ok: bool, actual: Any, expected: str, msg: str) -> None:
        checks.append(ProfileCheck(key=key, passed=ok, actual=actual, expected=expected, message=msg))
        if not ok:
            errors.append(f"{key}: {msg} (actual={actual!r}, expected={expected})")

    # 1. printer_model
    printer_model = _first_scalar(settings.get("printer_model"))
    record(
        "printer_model",
        printer_model == EXPECTED_PRINTER_MODEL,
        printer_model,
        EXPECTED_PRINTER_MODEL,
        "Printer model must target Bambu Lab P2S.",
    )

    # 2. textured_plate_temp (bed temperature for ABS)
    bed_temp = _parse_number(settings.get("textured_plate_temp"))
    bed_ok = bed_temp is not None and MIN_TEXTURED_PLATE_TEMP_C <= bed_temp <= MAX_TEXTURED_PLATE_TEMP_C
    record(
        "textured_plate_temp",
        bed_ok,
        settings.get("textured_plate_temp"),
        f"{MIN_TEXTURED_PLATE_TEMP_C:.0f}-{MAX_TEXTURED_PLATE_TEMP_C:.0f} °C",
        "ABS bed temperature on Textured PEI Plate must be 95-115 °C to prevent warping.",
    )

    # 3. fan_max_speed
    fan_max = _parse_number(settings.get("fan_max_speed"))
    fan_ok = fan_max is not None and 0.0 <= fan_max <= MAX_FAN_MAX_SPEED_PCT
    record(
        "fan_max_speed",
        fan_ok,
        settings.get("fan_max_speed"),
        f"<= {MAX_FAN_MAX_SPEED_PCT:.0f}%",
        "ABS max part-cooling fan speed must be <= 30% to avoid layer delamination and warping.",
    )

    # 4. overhang_fan_speed
    oh_fan = _parse_number(settings.get("overhang_fan_speed"))
    oh_ok = oh_fan is not None and 0.0 <= oh_fan <= MAX_OVERHANG_FAN_SPEED_PCT
    record(
        "overhang_fan_speed",
        oh_ok,
        settings.get("overhang_fan_speed"),
        f"<= {MAX_OVERHANG_FAN_SPEED_PCT:.0f}%",
        "ABS overhang fan speed must be <= 50%.",
    )

    # 5. filament_shrink
    shrink = _parse_number(settings.get("filament_shrink"))
    shrink_ok = shrink is not None and MIN_FILAMENT_SHRINK_PCT <= shrink <= MAX_FILAMENT_SHRINK_PCT
    record(
        "filament_shrink",
        shrink_ok,
        settings.get("filament_shrink"),
        f"{MIN_FILAMENT_SHRINK_PCT:.1f}%-{MAX_FILAMENT_SHRINK_PCT:.1f}%",
        "ABS filament_shrink must compensate for thermal shrinkage (98.5%-99.8%, < 100%).",
    )

    # 6. wall_loops
    walls = _parse_number(settings.get("wall_loops"))
    walls_ok = walls is not None and walls >= MIN_WALL_LOOPS
    record(
        "wall_loops",
        walls_ok,
        settings.get("wall_loops"),
        f">= {MIN_WALL_LOOPS}",
        "Functional ABS parts require at least 3 wall loops.",
    )

    # 7. sparse_infill_density
    infill = _parse_number(settings.get("sparse_infill_density"))
    infill_ok = infill is not None and infill >= MIN_SPARSE_INFILL_DENSITY_PCT
    record(
        "sparse_infill_density",
        infill_ok,
        settings.get("sparse_infill_density"),
        f">= {MIN_SPARSE_INFILL_DENSITY_PCT:.0f}%",
        "Functional ABS parts require at least 20% sparse infill density.",
    )

    # Advisory warnings for secondary ABS settings
    filament_type = _first_scalar(settings.get("filament_type"))
    if filament_type and str(filament_type).upper() != "ABS":
        warnings.append(f"filament_type is {filament_type!r} (expected 'ABS' for P2S ABS profile).")

    init_bed = _parse_number(settings.get("textured_plate_temp_initial_layer"))
    if init_bed is not None and init_bed < MIN_TEXTURED_PLATE_TEMP_C:
        warnings.append(
            f"textured_plate_temp_initial_layer is {init_bed:.0f} °C (< {MIN_TEXTURED_PLATE_TEMP_C:.0f} °C)."
        )

    return ProfileValidationResult(
        path=path,
        passed=len(errors) == 0,
        checks=checks,
        errors=errors,
        warnings=warnings,
        raw_settings_present=True,
    )


def validate_profile(path: Path) -> ProfileValidationResult:
    """Read Metadata/project_settings.config from a 3MF archive and validate P2S ABS targets."""
    path = Path(path)
    try:
        with open_safe_zip(path) as zf:
            if PROJECT_SETTINGS_MEMBER not in zf.namelist():
                return ProfileValidationResult(
                    path=path,
                    passed=False,
                    errors=[f"Missing required '{PROJECT_SETTINGS_MEMBER}' in 3MF archive."],
                    raw_settings_present=False,
                )
            raw = read_safe_zip_member(zf, PROJECT_SETTINGS_MEMBER)
            settings = json.loads(raw.decode("utf-8"))
            if not isinstance(settings, dict):
                return ProfileValidationResult(
                    path=path,
                    passed=False,
                    errors=[f"'{PROJECT_SETTINGS_MEMBER}' must contain a JSON object."],
                    raw_settings_present=False,
                )
    except Exception as exc:
        return ProfileValidationResult(
            path=path,
            passed=False,
            errors=[f"Failed to read 3MF profile settings: {exc}"],
            raw_settings_present=False,
        )

    return validate_profile_dict(settings, path=path)
