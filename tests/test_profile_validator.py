"""Unit and integration tests for Bambu Lab P2S ABS 3MF profile validation."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from p2s_pipeline.profile_validator import validate_profile, validate_profile_dict

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_valid_p2s_abs_profile_dict() -> None:
    settings = {
        "printer_model": "Bambu Lab P2S",
        "filament_type": ["ABS"],
        "textured_plate_temp": ["100"],
        "textured_plate_temp_initial_layer": ["100"],
        "fan_max_speed": ["20"],
        "overhang_fan_speed": ["35"],
        "filament_shrink": ["99.5%"],
        "wall_loops": "4",
        "sparse_infill_density": "30%",
    }
    res = validate_profile_dict(settings, Path("valid.3mf"))
    assert res.passed, res.errors
    assert all(c.passed for c in res.checks)


def test_missing_project_settings_fails(tmp_path: Path) -> None:
    archive = tmp_path / "no_settings.3mf"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    res = validate_profile(archive)
    assert not res.passed
    assert res.raw_settings_present is False
    assert any("project_settings.config" in e for e in res.errors)


def test_wrong_printer_model_and_low_walls_fail(tmp_path: Path) -> None:
    archive = tmp_path / "wrong_printer.3mf"
    cfg = {
        "printer_model": "Bambu Lab A1",
        "textured_plate_temp": ["100"],
        "fan_max_speed": ["20"],
        "overhang_fan_speed": ["35"],
        "filament_shrink": ["99.5%"],
        "wall_loops": "2",
        "sparse_infill_density": "25%",
    }
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("Metadata/project_settings.config", json.dumps(cfg))
    res = validate_profile(archive)
    assert not res.passed
    failed_keys = {c.key for c in res.checks if not c.passed}
    assert "printer_model" in failed_keys
    assert "wall_loops" in failed_keys


def test_real_staufach_3mf_reports_all_abs_profile_violations() -> None:
    path = REPO_ROOT / "models" / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf"
    res = validate_profile(path)
    assert not res.passed
    failed_keys = {c.key for c in res.checks if not c.passed}
    assert "textured_plate_temp" in failed_keys
    assert "fan_max_speed" in failed_keys
    assert "overhang_fan_speed" in failed_keys
    assert "sparse_infill_density" in failed_keys
    assert "filament_shrink" in failed_keys


def test_real_perfekt_3mf_passes_core_thermal_and_shrinkage_checks() -> None:
    path = REPO_ROOT / "models" / "Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf"
    res = validate_profile(path)
    assert res.passed, res.errors
    assert all(c.passed for c in res.checks)
