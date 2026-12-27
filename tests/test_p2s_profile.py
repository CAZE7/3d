"""Unit tests for Bambu Lab P2S ABS presets, validator, and 3MF injector."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import p2s_profile  # noqa: E402

SCHEMA_PATH = REPO_ROOT / "profiles" / "p2s" / "schema.json"
PRESET_020_PATH = REPO_ROOT / "profiles" / "p2s" / "abs-industrial-0.20mm.json"
PRESET_012_PATH = REPO_ROOT / "profiles" / "p2s" / "abs-industrial-0.12mm.json"
STAUFACH_3MF = REPO_ROOT / "models" / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf"
HATCH_PROP_3MF = (
    REPO_ROOT
    / "models"
    / "Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf"
)


class TestSchemaAndPresets(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = p2s_profile.load_schema(SCHEMA_PATH)

    def test_schema_tracks_32_keys_and_required_parameters(self) -> None:
        tracked = self.schema["tracked_keys"]
        self.assertEqual(len(tracked), 32)
        required_keys = {
            "during_print_exhaust_fan_speed",
            "textured_plate_temp",
            "textured_plate_temp_initial_layer",
            "hot_plate_temp",
            "fan_min_speed",
            "fan_max_speed",
            "overhang_fan_speed",
            "close_fan_the_first_x_layers",
            "filament_shrink",
            "outer_wall_speed",
            "inner_wall_speed",
            "default_acceleration",
            "enable_arc_fitting",
            "filament_scarf_seam_type",
        }
        self.assertTrue(required_keys.issubset(tracked.keys()))

    def test_repo_presets_pass_validation(self) -> None:
        for preset_path in (PRESET_020_PATH, PRESET_012_PATH):
            report = p2s_profile.validate_preset(preset_path, self.schema)
            self.assertTrue(report.ok, f"{preset_path} failed: {report.issues}")
            preset = p2s_profile.load_json(preset_path)
            self.assertEqual(preset["settings"]["during_print_exhaust_fan_speed"], ["20"])

    def test_invalid_preset_reports_range_and_type_errors(self) -> None:
        preset = p2s_profile.load_json(PRESET_020_PATH)
        preset["settings"]["during_print_exhaust_fan_speed"] = ["70"]
        preset["settings"]["textured_plate_temp"] = ["90"]
        preset["settings"]["filament_shrink"] = ["100%"]
        preset["settings"]["enable_arc_fitting"] = "0"
        del preset["settings"]["brim_width"]

        with tempfile.TemporaryDirectory() as tmpdir:
            bad_preset = Path(tmpdir) / "bad.json"
            bad_preset.write_text(json.dumps(preset), encoding="utf-8")
            report = p2s_profile.validate_preset(bad_preset, self.schema)

        self.assertFalse(report.ok)
        keys = {issue.key for issue in report.issues}
        self.assertEqual(
            keys,
            {
                "during_print_exhaust_fan_speed",
                "textured_plate_temp",
                "filament_shrink",
                "enable_arc_fitting",
                "brim_width",
            },
        )


class TestThreeMFValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = p2s_profile.load_schema(SCHEMA_PATH)

    def test_validate_staufach_reports_expected_violations(self) -> None:
        report = p2s_profile.validate_3mf(STAUFACH_3MF, self.schema)
        self.assertFalse(report.ok)
        issues_by_key = {issue.key: issue for issue in report.issues}

        self.assertIn("during_print_exhaust_fan_speed", issues_by_key)
        self.assertEqual(issues_by_key["during_print_exhaust_fan_speed"].actual, ["70"])
        self.assertIn("textured_plate_temp", issues_by_key)
        self.assertIn("hot_plate_temp", issues_by_key)
        self.assertIn("fan_min_speed", issues_by_key)
        self.assertIn("fan_max_speed", issues_by_key)
        self.assertIn("overhang_fan_speed", issues_by_key)
        self.assertIn("close_fan_the_first_x_layers", issues_by_key)
        self.assertIn("filament_shrink", issues_by_key)
        self.assertIn("outer_wall_speed", issues_by_key)
        self.assertIn("inner_wall_speed", issues_by_key)
        self.assertIn("default_acceleration", issues_by_key)
        self.assertIn("enable_arc_fitting", issues_by_key)
        self.assertIn("filament_scarf_seam_type", issues_by_key)
        self.assertIn("ProfileTitle", issues_by_key)
        self.assertEqual(report.profile_title_actual, "0.2mm layer, 2 walls, 15% infill")
        self.assertEqual(report.profile_title_expected, "0.2mm layer, 3 walls, 15% infill")

    def test_validate_hatch_prop_reports_exhaust_fan_and_stale_profile_title(self) -> None:
        report = p2s_profile.validate_3mf(HATCH_PROP_3MF, self.schema)
        self.assertFalse(report.ok)
        issues_by_key = {issue.key: issue for issue in report.issues}
        self.assertEqual(
            set(issues_by_key.keys()),
            {"during_print_exhaust_fan_speed", "ProfileTitle"},
        )
        self.assertEqual(issues_by_key["during_print_exhaust_fan_speed"].actual, ["70"])
        self.assertEqual(report.profile_title_actual, "0.2mm layer, 2 walls, 15% infill")
        self.assertEqual(report.profile_title_expected, "0.12mm layer, 4 walls, 30% infill")


class TestThreeMFInjection(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = p2s_profile.load_schema(SCHEMA_PATH)

    def _assert_injection_preserves_assets_and_passes(
        self,
        source_3mf: Path,
        preset_path: Path,
        expected_title: str,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "injected.3mf"
            report, summary = p2s_profile.inject_preset(
                input_path=source_3mf,
                preset_path=preset_path,
                output_path=out_path,
                schema=self.schema,
            )

            self.assertTrue(report.ok, f"Injected 3MF failed validation: {report.issues}")
            self.assertEqual(summary["profile_title"], expected_title)
            self.assertEqual(report.profile_title_actual, expected_title)

            with zipfile.ZipFile(source_3mf, "r") as src_z, zipfile.ZipFile(
                out_path, "r"
            ) as dst_z:
                self.assertEqual(src_z.namelist(), dst_z.namelist())
                for name in src_z.namelist():
                    if name in (
                        p2s_profile.PROJECT_SETTINGS_MEMBER,
                        p2s_profile.MODEL_XML_MEMBER,
                    ):
                        continue
                    self.assertEqual(
                        src_z.read(name),
                        dst_z.read(name),
                        f"Archive member changed unexpectedly: {name}",
                    )

                dst_xml = dst_z.read(p2s_profile.MODEL_XML_MEMBER).decode("utf-8")
                self.assertIn(
                    'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"',
                    dst_xml,
                )
                self.assertIn(
                    'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"',
                    dst_xml,
                )
                self.assertIn(
                    'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"',
                    dst_xml,
                )
                self.assertIn(
                    f'<metadata name="ProfileTitle">{expected_title}</metadata>',
                    dst_xml,
                )

                dst_cfg = json.loads(
                    dst_z.read(p2s_profile.PROJECT_SETTINGS_MEMBER).decode("utf-8")
                )
                self.assertEqual(dst_cfg["during_print_exhaust_fan_speed"], ["20"])
                self.assertEqual(dst_cfg["printer_model"], "Bambu Lab P2S")

    def test_inject_020_into_staufach(self) -> None:
        self._assert_injection_preserves_assets_and_passes(
            STAUFACH_3MF,
            PRESET_020_PATH,
            "0.2mm layer, 3 walls, 20% infill",
        )

    def test_inject_012_into_hatch_prop(self) -> None:
        self._assert_injection_preserves_assets_and_passes(
            HATCH_PROP_3MF,
            PRESET_012_PATH,
            "0.12mm layer, 4 walls, 30% infill",
        )

    def test_inject_broadcasts_multi_extruder_list_length(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "staufach_012.3mf"
            report, _ = p2s_profile.inject_preset(
                input_path=STAUFACH_3MF,
                preset_path=PRESET_012_PATH,
                output_path=out_path,
                schema=self.schema,
            )
            self.assertTrue(report.ok)
            with zipfile.ZipFile(out_path, "r") as zf:
                cfg = json.loads(
                    zf.read(p2s_profile.PROJECT_SETTINGS_MEMBER).decode("utf-8")
                )
            # Staufach originally had 3-slot lists for outer_wall_speed and default_acceleration.
            self.assertEqual(cfg["outer_wall_speed"], ["75", "75", "75"])
            self.assertEqual(cfg["default_acceleration"], ["6000", "6000", "6000"])

    def test_inject_refuses_in_place_and_existing_output_without_force(self) -> None:
        with self.assertRaises(ValueError):
            p2s_profile.inject_preset(
                input_path=STAUFACH_3MF,
                preset_path=PRESET_020_PATH,
                output_path=STAUFACH_3MF,
                schema=self.schema,
                force=True,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "existing.3mf"
            out_path.write_bytes(b"placeholder")
            with self.assertRaises(FileExistsError):
                p2s_profile.inject_preset(
                    input_path=STAUFACH_3MF,
                    preset_path=PRESET_020_PATH,
                    output_path=out_path,
                    schema=self.schema,
                    force=False,
                )

            report, _ = p2s_profile.inject_preset(
                input_path=STAUFACH_3MF,
                preset_path=PRESET_020_PATH,
                output_path=out_path,
                schema=self.schema,
                force=True,
            )
            self.assertTrue(report.ok)


class TestProfileTitleSync(unittest.TestCase):
    def test_insert_profile_title_when_missing(self) -> None:
        xml_bytes = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
            ' xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
            ' <metadata name="Application">BambuStudio-02.09.02.65</metadata>\n'
            " <resources/>\n"
            " <build/>\n"
            "</model>\n"
        ).encode("utf-8")
        updated = p2s_profile.update_model_profile_title(
            xml_bytes, "0.2mm layer, 3 walls, 20% infill"
        )
        self.assertEqual(
            p2s_profile.extract_profile_title(updated),
            "0.2mm layer, 3 walls, 20% infill",
        )
        self.assertIn(b'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"', updated)


class TestCLI(unittest.TestCase):
    def test_cli_validate_preset_and_inject(self) -> None:
        stdout = io.StringIO()
        with patch("sys.stdout", stdout):
            rc = p2s_profile.main(["validate-preset", str(REPO_ROOT / "profiles" / "p2s")])
        self.assertEqual(rc, 0)
        self.assertIn("[PASS]", stdout.getvalue())

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "cli_out.3mf"
            stdout = io.StringIO()
            with patch("sys.stdout", stdout):
                rc = p2s_profile.main(
                    [
                        "inject",
                        str(HATCH_PROP_3MF),
                        "--preset",
                        str(PRESET_020_PATH),
                        "--output",
                        str(out_path),
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(stdout.getvalue())
            self.assertTrue(payload["summary"]["validation_ok"])
            self.assertEqual(
                payload["summary"]["profile_title"],
                "0.2mm layer, 3 walls, 20% infill",
            )


if __name__ == "__main__":
    unittest.main()
