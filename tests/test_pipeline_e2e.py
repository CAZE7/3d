"""Integrationstests für Pipeline, Originalschutz, Skip-Logik, CLI und Workflows."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import trimesh
import yaml

from p2s_optimizer.pipeline import is_already_optimized, optimize_file, optimize_path
from p2s_optimizer.reporter import render_markdown_report
from p2s_optimizer.threemf_io import load_model, validate_3mf

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "optimize_p2s.py"
REAL_STL = REPO_ROOT / "models" / "light-large-vs30.stl"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_skip_already_optimized_filenames() -> None:
    assert is_already_optimized(Path("foo_P2S_ABS_optimiert.3mf")) is True
    assert is_already_optimized(Path("Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf")) is True
    assert is_already_optimized(Path("model_P2S_PETG_standard_optimiert.3mf")) is True
    assert is_already_optimized(Path("light-large-vs30.stl")) is False
    assert is_already_optimized(Path("raw_model.3mf")) is False


def test_never_overwrites_original_file(tmp_path: Path) -> None:
    src = tmp_path / "part.stl"
    trimesh.creation.box(extents=[25.0, 25.0, 15.0]).export(src)
    before_hash = _sha256(src)

    with pytest.raises(ValueError, match="identisch"):
        optimize_file(src, explicit_output=src)

    res = optimize_file(src, material="ABS", quality="industrial")
    assert res.skipped is False
    assert res.output_path is not None
    assert res.output_path.name == "part_P2S_ABS_optimiert.3mf"
    assert res.output_path.exists()
    assert _sha256(src) == before_hash


def test_directory_scan_skips_optimized_and_preserves_originals(tmp_path: Path) -> None:
    raw_stl = tmp_path / "bracket.stl"
    trimesh.creation.box(extents=[30.0, 20.0, 10.0]).export(raw_stl)

    already_opt = tmp_path / "existing_P2S_ABS_optimiert.3mf"
    already_opt.write_bytes(b"placeholder")

    results = optimize_path(tmp_path, material="PETG", quality="standard")
    by_name = {r.input_path.name: r for r in results}

    assert by_name["existing_P2S_ABS_optimiert.3mf"].skipped is True
    assert by_name["bracket.stl"].skipped is False
    assert by_name["bracket.stl"].output_path is not None
    assert by_name["bracket.stl"].output_path.name == "bracket_P2S_PETG_standard_optimiert.3mf"
    assert already_opt.read_bytes() == b"placeholder"


def test_end_to_end_real_model_light_large_vs30(tmp_path: Path) -> None:
    assert REAL_STL.exists(), f"Testmodell fehlt: {REAL_STL}"
    orig_hash = _sha256(REAL_STL)

    res = optimize_file(
        REAL_STL,
        material="ABS",
        quality="industrial",
        output_dir=tmp_path,
    )

    # Originaldatei darf nicht verändert worden sein
    assert _sha256(REAL_STL) == orig_hash

    assert res.skipped is False
    assert res.output_path is not None
    assert res.output_path.name == "light-large-vs30_P2S_ABS_optimiert.3mf"
    assert res.validation is not None
    assert res.validation.valid is True, f"Validierungsfehler: {res.validation.errors}"

    # 3MF erneut laden und Geometrie prüfen
    reloaded = load_model(res.output_path)
    assert len(reloaded.parts) == 1
    assert reloaded.parts[0].mesh.is_watertight
    assert pytest.approx(reloaded.parts[0].mesh.bounds[0][2], abs=1e-4) == 0.0

    # Deutscher Markdown-Bericht prüfen
    md = render_markdown_report([res])
    assert "Bambu Lab P2S" in md
    assert "light-large-vs30.stl" in md
    assert "nicht angegeben" in md
    assert "Bestanden" in md


def test_cli_end_to_end_and_validate_only(tmp_path: Path) -> None:
    report_md = tmp_path / "report.md"
    report_json = tmp_path / "report.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(CLI_SCRIPT),
            str(REAL_STL),
            "--material",
            "ABS",
            "--quality",
            "industrial",
            "--output-dir",
            str(tmp_path),
            "--report",
            str(report_md),
            "--json-report",
            str(report_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"
    assert report_md.exists()
    assert report_json.exists()

    parsed = json.loads(report_json.read_text(encoding="utf-8"))
    assert len(parsed) == 1
    assert parsed[0]["validation"]["valid"] is True

    generated_3mf = Path(parsed[0]["output_path"])
    val_proc = subprocess.run(
        [sys.executable, str(CLI_SCRIPT), "--validate-only", str(generated_3mf)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_proc.returncode == 0, f"stderr: {val_proc.stderr}"
    assert "[OK]" in val_proc.stdout


def test_github_workflows_valid_yaml() -> None:
    wf_dir = REPO_ROOT / ".github" / "workflows"
    workflows = sorted(wf_dir.glob("*.yml"))
    assert len(workflows) >= 2
    for wf in workflows:
        data = yaml.safe_load(wf.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert "jobs" in data
        # YAML 1.1 parst unquoted `on` als True
        assert True in data or "on" in data


def test_optimize_existing_3mf_preserves_metadata_and_parts(tmp_path: Path) -> None:
    ref_multipart = REPO_ROOT / "models" / "Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf"
    assert ref_multipart.exists()
    raw_copy = tmp_path / "hatch_prop_raw.3mf"
    raw_copy.write_bytes(ref_multipart.read_bytes())
    orig_hash = _sha256(raw_copy)

    res = optimize_file(raw_copy, material="ASA", quality="industrial", output_dir=tmp_path)
    assert _sha256(raw_copy) == orig_hash
    assert res.skipped is False
    assert res.output_path is not None
    assert res.output_path.name == "hatch_prop_raw_P2S_ASA_optimiert.3mf"
    assert len(res.part_analyses) == 5
    assert res.validation is not None and res.validation.valid is True

    reloaded = load_model(res.output_path)
    assert len(reloaded.parts) == 5
    assert reloaded.metadata.get("License") == "BY-NC-SA"
    assert reloaded.metadata.get("Designer") == "gnossong"
    for p in reloaded.parts:
        assert pytest.approx(p.mesh.bounds[0][2], abs=1e-4) == 0.0
