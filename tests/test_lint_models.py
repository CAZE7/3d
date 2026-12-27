"""Unit tests for scripts/lint_models.py."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.lint_models import lint_repository, main


VALID_README = """# Beispielmodell

Kurze Beschreibung.

## Dateien

| Datei | Format | Beschreibung |
|---|---|---|
| `model.3mf` | 3MF | Druckprojekt |

## Druckhinweise

- Drucker: Bambu Lab P2S
- Material: ABS
- Düsengröße / Schichthöhe: 0,4 mm / 0,2 mm
- Einstellungen oder Besonderheiten: keine

## Herkunft und Lizenz

- Autor: example-author
- Quelle / Original-URL: nicht angegeben
- Lizenz: BY-NC-SA
- Änderungen: keine
"""


def _write_3mf(path: Path, license_value: str | None = "BY-NC-SA") -> None:
    license_tag = (
        f'  <metadata name="License">{license_value}</metadata>\n'
        if license_value is not None
        else ""
    )
    xml_body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        '  <metadata name="Designer">tester</metadata>\n'
        f"{license_tag}"
        "  <resources/>\n"
        "  <build/>\n"
        "</model>\n"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("3D/3dmodel.model", xml_body)


class LintModelsTests(unittest.TestCase):
    def _create_base_repo(self, tmpdir: str) -> Path:
        root = Path(tmpdir)
        (root / "models").mkdir()
        (root / "models" / "README.md").write_text("# Modelle\n", encoding="utf-8")
        return root

    def _add_valid_model(
        self,
        root: Path,
        category: str = "fahrzeug",
        model_name: str = "example-part",
        filename: str = "example_part.3mf",
        readme_text: str | None = VALID_README,
        embedded_license: str | None = "BY-NC-SA",
    ) -> Path:
        model_dir = root / "models" / category / model_name
        model_dir.mkdir(parents=True, exist_ok=True)
        if readme_text is not None:
            (model_dir / "README.md").write_text(readme_text, encoding="utf-8")
        _write_3mf(model_dir / filename, license_value=embedded_license)
        return model_dir

    def test_valid_repository_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            self._add_valid_model(root)
            issues = lint_repository(root)
            self.assertEqual(issues, [])
            self.assertEqual(main(["--root", str(root)]), 0)

    def test_flat_file_under_models_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            _write_3mf(root / "models" / "flat_model.3mf")
            issues = lint_repository(root)
            self.assertTrue(any(i.rule == "layout" for i in issues))
            self.assertEqual(main(["--root", str(root)]), 1)

    def test_filename_with_space_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            self._add_valid_model(root, filename="example part.3mf")
            issues = lint_repository(root)
            self.assertTrue(any(i.rule == "filename" for i in issues))

    def test_invalid_directory_name_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            self._add_valid_model(root, category="Fahrzeug_Teile", model_name="Bad Name")
            issues = lint_repository(root)
            dir_errors = [i for i in issues if i.rule == "dir-name"]
            self.assertEqual(len(dir_errors), 2)

    def test_missing_readme_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            self._add_valid_model(root, readme_text=None)
            issues = lint_repository(root)
            self.assertTrue(any(i.rule == "readme-missing" for i in issues))

    def test_missing_readme_sections_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            self._add_valid_model(
                root,
                readme_text="# Model\n\n## Herkunft und Lizenz\n\n- Lizenz: MIT\n",
            )
            issues = lint_repository(root)
            section_errors = [i for i in issues if i.rule == "readme-section"]
            self.assertEqual(len(section_errors), 2)

    def test_unverified_or_empty_readme_license_fails(self) -> None:
        for bad_license in ("", "nicht angegeben", "Standard Digital File License"):
            with self.subTest(bad_license=bad_license):
                with tempfile.TemporaryDirectory() as tmpdir:
                    root = self._create_base_repo(tmpdir)
                    readme = VALID_README.replace("- Lizenz: BY-NC-SA", f"- Lizenz: {bad_license}")
                    self._add_valid_model(root, readme_text=readme)
                    issues = lint_repository(root)
                    self.assertTrue(any(i.rule == "readme-license" for i in issues))

    def test_embedded_standard_digital_file_license_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            self._add_valid_model(root, embedded_license="Standard Digital File License")
            issues = lint_repository(root)
            self.assertTrue(any(i.rule == "3mf-license" for i in issues))

    def test_corrupt_3mf_fails_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._create_base_repo(tmpdir)
            model_dir = self._add_valid_model(root)
            (model_dir / "broken.3mf").write_bytes(b"not a zip archive")
            issues = lint_repository(root)
            self.assertTrue(any(i.rule == "3mf-parse" for i in issues))

    def test_actual_repository_passes(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        issues = lint_repository(repo_root)
        self.assertEqual(issues, [], msg="\n".join(i.format() for i in issues))


if __name__ == "__main__":
    unittest.main()
