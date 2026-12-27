"""Unit and integration tests for the automated DFM geometry analyzer."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from dfm_analyzer.analyzer import analyze_path
from dfm_analyzer.cli import main as cli_main
from dfm_analyzer.geometry import compute_integrity, estimate_wall_thickness
from dfm_analyzer.parsers import parse_3mf, parse_stl
from dfm_analyzer.reporting import REPORT_COMMENT_MARKER, to_json, to_markdown

REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = REPO_ROOT / "models"
CONFIG_PATH = REPO_ROOT / "dfm-config.json"


def _make_box_mesh(
    sx: float, sy: float, sz: float, ox: float = 0.0, oy: float = 0.0, oz: float = 0.0
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Build a watertight axis-aligned box with outward-facing CCW triangles."""
    verts = [
        (ox, oy, oz),
        (ox + sx, oy, oz),
        (ox + sx, oy + sy, oz),
        (ox, oy + sy, oz),
        (ox, oy, oz + sz),
        (ox + sx, oy, oz + sz),
        (ox + sx, oy + sy, oz + sz),
        (ox, oy + sy, oz + sz),
    ]
    tris = [
        # Bottom (-Z)
        (0, 2, 1),
        (0, 3, 2),
        # Top (+Z)
        (4, 5, 6),
        (4, 6, 7),
        # Front (-Y)
        (0, 1, 5),
        (0, 5, 4),
        # Back (+Y)
        (3, 7, 6),
        (3, 6, 2),
        # Left (-X)
        (0, 4, 7),
        (0, 7, 3),
        # Right (+X)
        (1, 2, 6),
        (1, 6, 5),
    ]
    return verts, tris


def _write_ascii_stl(
    path: Path,
    verts: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
) -> None:
    lines = ["solid test_mesh"]
    for i0, i1, i2 in tris:
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        lines.append("  facet normal 0 0 0")
        lines.append("    outer loop")
        lines.append(f"      vertex {v0[0]} {v0[1]} {v0[2]}")
        lines.append(f"      vertex {v1[0]} {v1[1]} {v1[2]}")
        lines.append(f"      vertex {v2[0]} {v2[1]} {v2[2]}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append("endsolid test_mesh\n")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_binary_stl(
    path: Path,
    verts: list[tuple[float, float, float]],
    tris: list[tuple[int, int, int]],
) -> None:
    buf = bytearray(80)
    buf.extend(struct.pack("<I", len(tris)))
    for i0, i1, i2 in tris:
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        buf.extend(
            struct.pack(
                "<12fH",
                0.0, 0.0, 0.0,
                v0[0], v0[1], v0[2],
                v1[0], v1[1], v1[2],
                v2[0], v2[1], v2[2],
                0,
            )
        )
    path.write_bytes(bytes(buf))


class TestRepositoryModelsIntegration(unittest.TestCase):
    """Integration tests verifying acceptance criteria on real repository models."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = analyze_path(
            MODELS_DIR, config_path=CONFIG_PATH, base_dir=REPO_ROOT
        )
        cls.by_path = {fr.path: fr for fr in cls.report.files}

    def test_discovers_all_seven_mesh_objects(self) -> None:
        self.assertEqual(self.report.file_count, 3)
        self.assertEqual(self.report.part_count, 7)
        self.assertEqual(self.report.status, "FAIL")

    def test_staufach_flagged_with_exact_metrics(self) -> None:
        fr = self.by_path["models/Sprinter_907_Staufach_P2S_ABS_optimiert.3mf"]
        self.assertEqual(fr.status, "FAIL")
        self.assertEqual(fr.part_count, 1)

        # Metadata single-object vs two-part description warning
        self.assertTrue(fr.metadata_part_check.mismatch)
        self.assertEqual(fr.metadata_part_check.expected_min_parts, 2)
        self.assertEqual(fr.metadata_part_check.actual_parts, 1)
        self.assertIn("METADATA_PART_MISMATCH", [f.code for f in fr.findings])

        part = fr.parts[0]
        self.assertTrue(part.integrity.watertight)
        self.assertAlmostEqual(part.overhangs.overhang_45_area_mm2, 10874.5, places=1)
        self.assertAlmostEqual(part.overhangs.overhang_45_pct, 10.35, places=2)
        self.assertAlmostEqual(part.overhangs.overhang_60_area_mm2, 9328.2, places=1)
        self.assertAlmostEqual(part.overhangs.overhang_60_pct, 8.88, places=2)
        self.assertAlmostEqual(part.overhangs.horizontal_ceiling_area_mm2, 7279.5, places=1)

        # Right-edge brim clearance = 4.35 mm
        self.assertAlmostEqual(part.clearance.brim_width_mm, 6.0, places=2)
        self.assertAlmostEqual(part.clearance.right_clearance_mm, 4.35, places=2)
        self.assertAlmostEqual(part.clearance.min_xy_clearance_mm, 4.35, places=2)

        # Flipping 180 deg around X worsens overhangs to 20.64% and ceilings to 19,430.5 mm2
        self.assertIsNotNone(part.orientation.flip_x_180)
        fx = part.orientation.flip_x_180
        assert fx is not None
        self.assertAlmostEqual(fx.overhang_45_pct, 20.64, places=2)
        self.assertAlmostEqual(fx.horizontal_ceiling_area_mm2, 19430.5, places=1)

        finding_codes = {f.code for f in part.findings}
        self.assertIn("OVERHANG_45", finding_codes)
        self.assertIn("HORIZONTAL_CEILING", finding_codes)
        self.assertIn("BRIM_CLEARANCE", finding_codes)

    def test_dashboard_hatch_prop_all_five_parts_pass(self) -> None:
        fr = self.by_path[
            "models/Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf"
        ]
        self.assertEqual(fr.status, "PASS")
        self.assertEqual(fr.part_count, 5)
        self.assertFalse(fr.metadata_part_check.mismatch)
        for part in fr.parts:
            self.assertEqual(part.status, "PASS", f"Unexpected findings on {part.name}: {part.findings}")
            self.assertTrue(part.integrity.watertight)
            self.assertLess(part.overhangs.overhang_45_pct, 0.6)
            self.assertGreater(part.clearance.min_xy_clearance_mm, 5.0)

    def test_light_large_vs30_stl_passes(self) -> None:
        fr = self.by_path["models/light-large-vs30.stl"]
        self.assertEqual(fr.status, "PASS")
        self.assertEqual(fr.file_format, "stl_binary")
        self.assertEqual(fr.part_count, 1)
        part = fr.parts[0]
        self.assertTrue(part.integrity.watertight)
        self.assertEqual(part.overhangs.horizontal_ceiling_area_mm2, 0.0)

    def test_deterministic_json_and_markdown_output(self) -> None:
        report2 = analyze_path(MODELS_DIR, config_path=CONFIG_PATH, base_dir=REPO_ROOT)
        self.assertEqual(to_json(self.report), to_json(report2))
        md1 = to_markdown(self.report)
        md2 = to_markdown(report2)
        self.assertEqual(md1, md2)
        self.assertTrue(md1.startswith(REPORT_COMMENT_MARKER))


class TestSyntheticGeometryAndConfig(unittest.TestCase):
    """Unit tests for STL/3MF edge cases, wall thickness, integrity, security, and config overrides."""

    def test_ascii_and_binary_stl_parsing(self) -> None:
        verts, tris = _make_box_mesh(20.0, 20.0, 10.0)
        with tempfile.TemporaryDirectory() as tmp:
            p_ascii = Path(tmp) / "box_ascii.stl"
            p_bin = Path(tmp) / "box_bin.stl"
            _write_ascii_stl(p_ascii, verts, tris)
            _write_binary_stl(p_bin, verts, tris)

            parsed_a = parse_stl(p_ascii)
            parsed_b = parse_stl(p_bin)
            self.assertEqual(parsed_a.file_format, "stl_ascii")
            self.assertEqual(parsed_b.file_format, "stl_binary")

            int_a = compute_integrity(parsed_a.objects[0].vertices, parsed_a.objects[0].triangles)
            int_b = compute_integrity(parsed_b.objects[0].vertices, parsed_b.objects[0].triangles)
            self.assertTrue(int_a.watertight)
            self.assertTrue(int_b.watertight)
            self.assertAlmostEqual(int_a.volume_mm3, 4000.0, places=1)
            self.assertAlmostEqual(int_b.volume_mm3, 4000.0, places=1)

    def test_mesh_integrity_defects_detected(self) -> None:
        verts, tris = _make_box_mesh(10.0, 10.0, 10.0)

        # Open mesh (remove top face) -> boundary edges
        open_metrics = compute_integrity(verts, tris[:-2])
        self.assertFalse(open_metrics.watertight)
        self.assertGreater(open_metrics.boundary_edges, 0)

        # Flipped triangle -> inconsistent winding
        flipped = list(tris)
        i0, i1, i2 = flipped[0]
        flipped[0] = (i0, i2, i1)
        winding_metrics = compute_integrity(verts, flipped)
        self.assertFalse(winding_metrics.watertight)
        self.assertGreater(winding_metrics.inconsistent_winding_edges, 0)

        # Degenerate triangle
        with_degen = list(tris) + [(0, 0, 1)]
        degen_metrics = compute_integrity(verts, with_degen)
        self.assertEqual(degen_metrics.degenerate_triangles, 1)

    def test_thin_wall_flagged_and_thick_wall_passes(self) -> None:
        thin_v, thin_t = _make_box_mesh(40.0, 40.0, 0.5)
        thick_v, thick_t = _make_box_mesh(40.0, 40.0, 2.4)

        thin_m = estimate_wall_thickness(thin_v, thin_t, sample_count=60)
        thick_m = estimate_wall_thickness(thick_v, thick_t, sample_count=60)

        self.assertIsNotNone(thin_m.p05_wall_thickness_mm)
        self.assertIsNotNone(thick_m.p05_wall_thickness_mm)
        assert thin_m.p05_wall_thickness_mm is not None
        assert thick_m.p05_wall_thickness_mm is not None
        self.assertAlmostEqual(thin_m.p05_wall_thickness_mm, 0.5, places=1)
        self.assertAlmostEqual(thick_m.p05_wall_thickness_mm, 2.4, places=1)

    def test_config_threshold_change_alters_status_without_code_change(self) -> None:
        base_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        # Relax Staufach thresholds via per-model override so it becomes PASS
        base_cfg["model_overrides"] = {
            "models/Sprinter_907_Staufach_P2S_ABS_optimiert.3mf": {
                "thresholds": {
                    "overhang_45_pct": {"warn": 15.0, "fail": 25.0},
                    "overhang_60_pct": {"warn": 15.0, "fail": 25.0},
                    "horizontal_ceiling_area_mm2": {"warn": 10000.0, "fail": 20000.0},
                    "min_brim_clearance_mm": {"warn": 3.0, "fail": 1.0},
                    "warn_on_metadata_part_mismatch": False,
                    "warn_on_better_orientation": False,
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "custom-config.json"
            cfg_file.write_text(json.dumps(base_cfg), encoding="utf-8")

            report = analyze_path(
                MODELS_DIR / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf",
                config_path=cfg_file,
                base_dir=REPO_ROOT,
            )
            self.assertEqual(report.status, "PASS")

    def test_rejects_unsafe_xml_doctype_in_3mf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_3mf = Path(tmp) / "unsafe.3mf"
            with zipfile.ZipFile(bad_3mf, "w") as zf:
                zf.writestr(
                    "3D/3dmodel.model",
                    '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><model/>',
                )
            with self.assertRaises(ValueError):
                parse_3mf(bad_3mf)

    def test_cli_exit_codes_and_output_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            json_out = Path(tmp) / "out.json"
            md_out = Path(tmp) / "out.md"

            # Passing STL -> exit code 0
            rc_pass = cli_main(
                [
                    str(MODELS_DIR / "light-large-vs30.stl"),
                    "--config",
                    str(CONFIG_PATH),
                    "--format",
                    "none",
                    "--json-out",
                    str(json_out),
                    "--markdown-out",
                    str(md_out),
                ]
            )
            self.assertEqual(rc_pass, 0)
            self.assertTrue(json_out.is_file())
            self.assertTrue(md_out.is_file())
            parsed_json = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertEqual(parsed_json["status"], "PASS")

            # Failing Staufach -> exit code 1
            rc_fail = cli_main(
                [
                    str(MODELS_DIR / "Sprinter_907_Staufach_P2S_ABS_optimiert.3mf"),
                    "--config",
                    str(CONFIG_PATH),
                    "--format",
                    "none",
                ]
            )
            self.assertEqual(rc_fail, 1)


if __name__ == "__main__":
    unittest.main()
