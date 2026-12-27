#!/usr/bin/env python3
"""Automated validation tests for Sprinter_907_Staufach_P2S_ABS_optimiert_v2.3mf."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from patch_staufach_p2s_abs import (
    DEFAULT_OUTPUT,
    DEFAULT_SOURCE,
    FILAMENT_OVERRIDES,
    MODEL_METADATA_ENTRY,
    NEW_PROFILE_TITLE,
    PROCESS_OVERRIDES,
    PROJECT_SETTINGS_ENTRY,
    patch_3mf,
)

EXPECTED_SOURCE_SHA256 = (
    "64ab802385f8ad1585544b48ee8e34e287c3bdf14899668caee88aa85f0063ec"
)
MESH_ENTRY = "3D/Objects/object_3.model"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class TestStaufachP2SAbs(unittest.TestCase):
    def test_source_file_is_byte_identical(self) -> None:
        self.assertTrue(DEFAULT_SOURCE.is_file(), f"Missing source file: {DEFAULT_SOURCE}")
        self.assertEqual(sha256_file(DEFAULT_SOURCE), EXPECTED_SOURCE_SHA256)

    def test_output_is_valid_zip_with_matching_entries(self) -> None:
        self.assertTrue(DEFAULT_OUTPUT.is_file(), f"Missing output file: {DEFAULT_OUTPUT}")
        with zipfile.ZipFile(DEFAULT_SOURCE, "r") as src_zip, zipfile.ZipFile(
            DEFAULT_OUTPUT, "r"
        ) as dst_zip:
            self.assertIsNone(dst_zip.testzip())
            self.assertEqual(dst_zip.namelist(), src_zip.namelist())
            for src_info, dst_info in zip(src_zip.infolist(), dst_zip.infolist()):
                self.assertEqual(dst_info.compress_type, src_info.compress_type)

    def test_project_settings_thermal_cooling_shrinkage_and_motion(self) -> None:
        with zipfile.ZipFile(DEFAULT_SOURCE, "r") as src_zip, zipfile.ZipFile(
            DEFAULT_OUTPUT, "r"
        ) as dst_zip:
            src_cfg = json.loads(src_zip.read(PROJECT_SETTINGS_ENTRY).decode("utf-8"))
            dst_cfg = json.loads(dst_zip.read(PROJECT_SETTINGS_ENTRY).decode("utf-8"))

        # Thermal plate temperatures
        for key in (
            "textured_plate_temp",
            "textured_plate_temp_initial_layer",
            "hot_plate_temp",
            "hot_plate_temp_initial_layer",
            "eng_plate_temp",
            "eng_plate_temp_initial_layer",
        ):
            self.assertEqual(dst_cfg[key], ["100"], f"Unexpected value for {key}")

        # Cooling and shrinkage matching reference P2S ABS PERFEKT profile
        self.assertEqual(dst_cfg["fan_min_speed"], ["0"])
        self.assertEqual(dst_cfg["fan_max_speed"], ["20"])
        self.assertEqual(dst_cfg["overhang_fan_speed"], ["35"])
        self.assertEqual(dst_cfg["overhang_fan_threshold"], ["50%"])
        self.assertEqual(dst_cfg["close_fan_the_first_x_layers"], ["4"])
        self.assertEqual(dst_cfg["no_slow_down_for_cooling_on_outwalls"], ["1"])
        self.assertEqual(dst_cfg["filament_shrink"], ["99.5%"])
        self.assertEqual(dst_cfg["filament_scarf_seam_type"], ["contour"])

        # Motion & structural settings preserving 3-element array lengths
        self.assertEqual(len(dst_cfg["outer_wall_speed"]), len(src_cfg["outer_wall_speed"]))
        self.assertEqual(dst_cfg["outer_wall_speed"], ["75", "75", "75"])

        self.assertEqual(len(dst_cfg["inner_wall_speed"]), len(src_cfg["inner_wall_speed"]))
        self.assertEqual(dst_cfg["inner_wall_speed"], ["140", "140", "140"])

        self.assertEqual(
            len(dst_cfg["default_acceleration"]), len(src_cfg["default_acceleration"])
        )
        self.assertEqual(dst_cfg["default_acceleration"], ["6000", "6000", "6000"])

        self.assertEqual(dst_cfg["enable_arc_fitting"], "1")
        self.assertEqual(dst_cfg["sparse_infill_density"], "20%")
        self.assertEqual(dst_cfg["brim_width"], "8")

        # different_settings_to_system[0] (process) and [2] (filament)
        diff = dst_cfg["different_settings_to_system"]
        self.assertIsInstance(diff, list)
        self.assertGreaterEqual(len(diff), 3)

        src_process_keys = {
            k for k in src_cfg["different_settings_to_system"][0].split(";") if k
        }
        dst_process_keys = [k for k in diff[0].split(";") if k]
        self.assertEqual(dst_process_keys, sorted(set(dst_process_keys)))
        self.assertTrue(src_process_keys.issubset(dst_process_keys))
        self.assertTrue(set(PROCESS_OVERRIDES.keys()).issubset(dst_process_keys))

        dst_filament_keys = [k for k in diff[2].split(";") if k]
        self.assertEqual(dst_filament_keys, sorted(set(dst_filament_keys)))
        self.assertEqual(set(dst_filament_keys), set(FILAMENT_OVERRIDES.keys()))

    def test_profile_title_and_xml_metadata(self) -> None:
        with zipfile.ZipFile(DEFAULT_OUTPUT, "r") as dst_zip:
            xml_bytes = dst_zip.read(MODEL_METADATA_ENTRY)

        root = ET.fromstring(xml_bytes)
        titles = [
            elem.text
            for elem in root.iter()
            if elem.tag.endswith("metadata") and elem.attrib.get("name") == "ProfileTitle"
        ]
        self.assertEqual(titles, [NEW_PROFILE_TITLE])

    def test_mesh_and_unmodified_entries_preserved_byte_for_byte(self) -> None:
        patched_entries = {PROJECT_SETTINGS_ENTRY, MODEL_METADATA_ENTRY}
        with zipfile.ZipFile(DEFAULT_SOURCE, "r") as src_zip, zipfile.ZipFile(
            DEFAULT_OUTPUT, "r"
        ) as dst_zip:
            self.assertEqual(dst_zip.read(MESH_ENTRY), src_zip.read(MESH_ENTRY))
            for name in src_zip.namelist():
                if name not in patched_entries:
                    self.assertEqual(
                        dst_zip.read(name),
                        src_zip.read(name),
                        f"Non-patched entry {name} was altered",
                    )

    def test_patcher_refuses_in_place_overwrite_and_is_repeatable(self) -> None:
        with self.assertRaises(ValueError):
            patch_3mf(DEFAULT_SOURCE, DEFAULT_SOURCE)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_out = Path(tmpdir) / "repeatable.3mf"
            patch_3mf(DEFAULT_SOURCE, tmp_out)
            self.assertEqual(sha256_file(tmp_out), sha256_file(DEFAULT_OUTPUT))


if __name__ == "__main__":
    unittest.main()
