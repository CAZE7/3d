"""Unit-Tests für P2S-Profile, 3MF-Packaging, Metadaten-Erhalt und Validierung."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
import trimesh

from p2s_optimizer.profiles import (
    MATERIAL_PRESETS,
    P2S_PRINTER_MODEL,
    P2S_PRINTER_SETTINGS_ID,
    QUALITY_PROFILES,
    build_project_settings,
)
from p2s_optimizer.threemf_io import LoadedModelPart, load_model, validate_3mf, write_p2s_3mf


@pytest.mark.parametrize("material", sorted(MATERIAL_PRESETS.keys()))
@pytest.mark.parametrize("quality", sorted(QUALITY_PROFILES.keys()))
def test_build_project_settings_all_presets(material: str, quality: str) -> None:
    settings = build_project_settings(material=material, quality=quality, enable_support=True)
    assert settings["printer_model"] == P2S_PRINTER_MODEL
    assert settings["printer_settings_id"] == P2S_PRINTER_SETTINGS_ID
    assert settings["printable_area"] == ["0x0", "256x0", "256x256", "0x256"]
    assert settings["printable_height"] == "256"
    assert settings["filament_type"] == [material]
    assert settings["enable_support"] == "1"

    if quality == "industrial":
        assert settings["layer_height"] == "0.12"
        assert settings["wall_loops"] == "4"
        assert settings["sparse_infill_density"] == "30%"
        assert settings["precise_outer_wall"] == "1"
        assert settings["seam_slope_type"] == "contour"
        assert settings["enable_arc_fitting"] == "1"
    else:
        assert settings["layer_height"] == "0.2"
        assert settings["wall_loops"] == "3"
        assert settings["sparse_infill_density"] == "15%"


def test_write_validate_and_reload_3mf(tmp_path: Path) -> None:
    mesh = trimesh.creation.box(extents=[40.0, 30.0, 12.0])
    mesh.apply_translation([128.0, 128.0, 6.0])

    out_path = tmp_path / "sample_P2S_ABS_optimiert.3mf"
    settings = build_project_settings(material="ABS", quality="industrial", enable_support=False)
    write_p2s_3mf(
        out_path,
        [LoadedModelPart(name="sample", mesh=mesh)],
        settings,
        source_metadata={"Title": "Testmodell", "License": "MIT", "Designer": "TestAutor"},
        source_filename="sample.stl",
    )

    val = validate_3mf(out_path)
    assert val.valid is True, f"Validierungsfehler: {val.errors}"
    assert val.summary["printer_model"] == P2S_PRINTER_MODEL
    assert val.summary["layer_height"] == "0.12"
    assert val.summary["filament_type"] == ["ABS"]

    # Archivstruktur & Metadaten-Erhalt prüfen
    reloaded = load_model(out_path)
    assert len(reloaded.parts) == 1
    assert reloaded.metadata["Title"] == "Testmodell"
    assert reloaded.metadata["License"] == "MIT"
    assert reloaded.metadata["Designer"] == "TestAutor"
    assert pytest.approx(reloaded.parts[0].mesh.bounds[0][2], abs=1e-4) == 0.0
    assert pytest.approx(reloaded.parts[0].mesh.extents[0], abs=1e-4) == 40.0


def test_validate_3mf_rejects_corrupt_or_non_p2s(tmp_path: Path) -> None:
    bad_zip = tmp_path / "broken.3mf"
    bad_zip.write_bytes(b"not a zip")
    res_bad = validate_3mf(bad_zip)
    assert res_bad.valid is False

    # Gültige 3MF mit falschem printer_model manipulieren
    mesh = trimesh.creation.box(extents=[20.0, 20.0, 20.0])
    mesh.apply_translation([128.0, 128.0, 10.0])
    wrong_printer = tmp_path / "wrong_printer.3mf"
    settings = build_project_settings(material="ABS", quality="industrial")
    settings["printer_model"] = "Generic Printer"
    write_p2s_3mf(wrong_printer, [LoadedModelPart(name="box", mesh=mesh)], settings)

    res_wrong = validate_3mf(wrong_printer)
    assert res_wrong.valid is False
    assert any("printer_model" in err for err in res_wrong.errors)


def test_load_existing_repo_reference_3mf() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    ref_3mf = repo_root / "models" / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf"
    assert ref_3mf.exists()

    loaded = load_model(ref_3mf)
    assert len(loaded.parts) == 1
    assert len(loaded.parts[0].mesh.faces) > 1000
    assert "Title" in loaded.metadata

    val = validate_3mf(ref_3mf)
    assert val.valid is True
    with zipfile.ZipFile(ref_3mf, "r") as zf:
        cfg = json.loads(zf.read("Metadata/project_settings.config"))
    assert cfg["printer_model"] == P2S_PRINTER_MODEL
