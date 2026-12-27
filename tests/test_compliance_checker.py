"""Unit and integration tests for repository layout and metadata compliance."""

from __future__ import annotations

from pathlib import Path

from p2s_pipeline.compliance_checker import (
    GITHUB_MAX_SIZE_BYTES,
    GITHUB_WARN_SIZE_BYTES,
    check_compliance,
    check_repo_compliance,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _valid_readme(author: str = "Jane Doe", license_name: str = "CC-BY-4.0") -> str:
    return (
        "# Kabelhalter\n\n"
        "Kurze Beschreibung.\n\n"
        "## Dateien\n\n"
        "| Datei | Format | Beschreibung |\n|---|---|---|\n| `kabelhalter.3mf` | 3MF | Druckprojekt |\n\n"
        "## Druckhinweise\n\n"
        "- Drucker: Bambu Lab P2S\n\n"
        "## Herkunft und Lizenz\n\n"
        f"- Autor: {author}\n"
        "- Quelle / Original-URL:\n"
        f"- Lizenz: {license_name}\n"
        "- Änderungen:\n"
    )


def test_compliant_model_directory_passes(tmp_path: Path) -> None:
    model_dir = tmp_path / "models" / "haushalt" / "kabelhalter"
    model_dir.mkdir(parents=True)
    (model_dir / "README.md").write_text(_valid_readme(), encoding="utf-8")
    model_3mf = model_dir / "kabelhalter_P2S_ABS.3mf"
    model_3mf.write_bytes(b"placeholder")
    model_stl = model_dir / "kabelhalter.stl"
    model_stl.write_bytes(b"placeholder")

    res_3mf = check_compliance(model_3mf, repo_root=tmp_path)
    assert res_3mf.passed, res_3mf.errors
    assert res_3mf.folder_compliant is True
    assert res_3mf.filename_url_safe is True
    assert res_3mf.readme_compliant is True
    assert res_3mf.author_status == "specified"
    assert res_3mf.license_status == "specified"

    res_stl = check_compliance(model_stl, repo_root=tmp_path)
    assert res_stl.passed, res_stl.errors
    assert res_stl.has_3mf_packaging is True


def test_missing_author_and_license_flagged_as_unknown(tmp_path: Path) -> None:
    model_dir = tmp_path / "models" / "auto" / "halter"
    model_dir.mkdir(parents=True)
    (model_dir / "README.md").write_text(_valid_readme(author="", license_name=""), encoding="utf-8")
    model_3mf = model_dir / "halter_P2S_ABS.3mf"
    model_3mf.write_bytes(b"placeholder")

    res = check_compliance(model_3mf, repo_root=tmp_path)
    assert res.passed, res.errors
    assert res.author_status == "unknown (nicht angegeben)"
    assert res.license_status == "unknown (nicht angegeben)"
    assert any("Autor" in w for w in res.warnings)
    assert any("Lizenz" in w for w in res.warnings)


def test_size_thresholds_warning_and_error(tmp_path: Path, monkeypatch) -> None:
    model_dir = tmp_path / "models" / "auto" / "bigpart"
    model_dir.mkdir(parents=True)
    (model_dir / "README.md").write_text(_valid_readme(), encoding="utf-8")
    f = model_dir / "bigpart.3mf"
    f.write_bytes(b"x")

    target = f.resolve()

    class FakeStat:
        def __init__(self, size: int) -> None:
            self.st_size = size

    orig_stat = Path.stat

    def fake_stat_warn(self: Path, *args, **kwargs):
        if self == target:
            return FakeStat(GITHUB_WARN_SIZE_BYTES + 1)
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake_stat_warn)
    res_warn = check_compliance(f, repo_root=tmp_path)
    assert res_warn.passed
    assert any("50 MB" in w for w in res_warn.warnings)

    def fake_stat_err(self: Path, *args, **kwargs):
        if self == target:
            return FakeStat(GITHUB_MAX_SIZE_BYTES + 1)
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake_stat_err)
    res_err = check_compliance(f, repo_root=tmp_path)
    assert not res_err.passed
    assert any("100 MB" in e for e in res_err.errors)


def test_real_repo_compliance_catches_all_baseline_issues() -> None:
    summary = check_repo_compliance([REPO_ROOT / "models"], repo_root=REPO_ROOT)
    assert summary.total_models == 3
    assert summary.folder_compliant_count == 0

    by_name = {r.path.name: r for r in summary.results}

    perfekt = by_name["Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf"]
    assert perfekt.filename_url_safe is False
    assert perfekt.readme_present is False
    assert any("URL-safe" in e for e in perfekt.errors)
    assert any("README.md" in e for e in perfekt.errors)

    light_stl = by_name["light-large-vs30.stl"]
    assert light_stl.has_3mf_packaging is False
    assert any("3MF" in e for e in light_stl.errors)
