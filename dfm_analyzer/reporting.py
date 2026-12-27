"""Deterministic JSON and PR-friendly Markdown report formatters."""

from __future__ import annotations

import json

from .models import AnalysisReport, FileReport, PartReport

REPORT_COMMENT_MARKER = "<!-- dfm-geometry-report -->"

STATUS_ICON = {
    "PASS": "PASS",
    "WARN": "WARN",
    "FAIL": "FAIL",
}


def to_json(report: AnalysisReport) -> str:
    """Serialize an AnalysisReport to deterministic formatted JSON."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


def _fmt_wall(part: PartReport) -> str:
    p05 = part.wall_thickness.p05_wall_thickness_mm
    if p05 is None:
        return "n/a"
    return f"{p05:.2f} mm"


def _fmt_orientation(part: PartReport) -> str:
    ori = part.orientation
    if ori.better_orientation_available:
        return f"{ori.current_score:.2f} -> `{ori.best_orientation}` ({ori.best_score:.2f})"
    return f"{ori.current_score:.2f} (optimal)"


def _fmt_clearance(part: PartReport) -> str:
    c = part.clearance
    brim_note = f" (brim {c.brim_width_mm:.0f} mm)" if c.brim_active else ""
    return f"{c.min_xy_clearance_mm:.2f} mm{brim_note}"


def _build_print_notes(fr: FileReport) -> list[str]:
    lines: list[str] = []
    p = fr.plate_settings
    printer_str = p.printer_model or "Bambu Lab P2S"
    mat_str = p.filament_type or "nicht angegeben"
    lines.append(f"- Datei: `{fr.path}`")
    lines.append(f"- Drucker: {printer_str} ({p.printable_width_mm:.0f}x{p.printable_depth_mm:.0f}x{p.printable_height_mm:.0f} mm)")
    lines.append(f"- Material: {mat_str}")
    lines.append(f"- Düsengröße: {p.nozzle_diameter_mm:.1f} mm")
    for part in fr.parts:
        c = part.clearance
        ov = part.overhangs
        lines.append(
            f"- Teil `{part.name}`: {part.bounding_box.size_x:.1f}x{part.bounding_box.size_y:.1f}x{part.bounding_box.size_z:.1f} mm, "
            f"Überhänge >45°: {ov.overhang_45_pct:.2f}% ({ov.overhang_45_area_mm2:.1f} mm²), "
            f"Decken: {ov.horizontal_ceiling_area_mm2:.1f} mm², "
            f"Randabstand: {c.min_xy_clearance_mm:.2f} mm"
        )
    return lines


def to_markdown(report: AnalysisReport) -> str:
    """Render an AnalysisReport as concise PR-ready Markdown."""
    lines: list[str] = [
        REPORT_COMMENT_MARKER,
        f"## DFM Geometry Report (`{report.status}`)",
        "",
        (
            f"- **Profile:** `{report.profile}` | "
            f"**Files:** {report.file_count} | "
            f"**Parts:** {report.part_count} | "
            f"**FAIL:** {report.fail_count} | "
            f"**WARN:** {report.warn_count} | "
            f"**PASS:** {report.pass_count}"
        ),
        "",
    ]

    if not report.files:
        lines.append("No `.3mf` or `.stl` files were found.")
        return "\n".join(lines) + "\n"

    lines.extend(
        [
            "### Part Summary",
            "",
            "| File | Part | Status | Watertight | >45° Overhang | >60° Overhang | Ceiling | Min Wall (p05) | Orientation Score | Min Brim Clearance |",
            "|---|---|---|---|---:|---:|---:|---:|---|---:|",
        ]
    )

    for fr in report.files:
        for part in fr.parts:
            ov = part.overhangs
            wt = "Yes" if part.integrity.watertight else "No"
            lines.append(
                f"| `{fr.path}` | `{part.name}` | **{STATUS_ICON[part.status]}** | {wt} | "
                f"{ov.overhang_45_pct:.2f}% ({ov.overhang_45_area_mm2:.1f} mm²) | "
                f"{ov.overhang_60_pct:.2f}% ({ov.overhang_60_area_mm2:.1f} mm²) | "
                f"{ov.horizontal_ceiling_area_mm2:.1f} mm² | "
                f"{_fmt_wall(part)} | "
                f"{_fmt_orientation(part)} | "
                f"{_fmt_clearance(part)} |"
            )

    # Findings & Details per file
    has_findings = any(
        fr.findings or any(p.findings for p in fr.parts) for fr in report.files
    )
    lines.append("")
    lines.append("### Findings & Orientation Checks")
    lines.append("")

    if not has_findings:
        lines.append("All analyzed parts passed configured DFM thresholds with no warnings or failures.")
    else:
        for fr in report.files:
            file_has_issues = bool(fr.findings) or any(p.findings for p in fr.parts)
            if not file_has_issues:
                continue
            lines.append(f"#### `{fr.path}` (**{fr.status}**)")
            for finding in fr.findings:
                lines.append(f"- **[{finding.severity}] `{finding.code}`:** {finding.message}")
            for part in fr.parts:
                for finding in part.findings:
                    lines.append(
                        f"- **[{finding.severity}] `{part.name}` / `{finding.code}`:** {finding.message}"
                    )
                if part.orientation.flip_x_180 is not None and part.findings:
                    fx = part.orientation.flip_x_180
                    lines.append(
                        f"- **Orientation check (`{part.name}` `flip_x_180`):** "
                        f">45° overhangs = {fx.overhang_45_pct:.2f}% ({fx.overhang_45_area_mm2:.1f} mm²), "
                        f"horizontal ceilings = {fx.horizontal_ceiling_area_mm2:.1f} mm²."
                    )
                c = part.clearance
                if part.findings:
                    lines.append(
                        f"- **Plate placement (`{part.name}`, plate {c.plate_id}):** "
                        f"part X=[{c.part_x_range_mm[0]:.2f}, {c.part_x_range_mm[1]:.2f}] mm, "
                        f"brimmed X=[{c.brimmed_x_range_mm[0]:.2f}, {c.brimmed_x_range_mm[1]:.2f}] mm "
                        f"(left={c.left_clearance_mm:.2f} mm, right={c.right_clearance_mm:.2f} mm, "
                        f"front={c.front_clearance_mm:.2f} mm, back={c.back_clearance_mm:.2f} mm)."
                    )
            lines.append("")

    lines.extend(
        [
            "<details>",
            "<summary>Copyable print notes (for MODEL_TEMPLATE.md)</summary>",
            "",
        ]
    )
    for fr in report.files:
        lines.extend(_build_print_notes(fr))
        lines.append("")
    lines.append("</details>")
    lines.append("")

    return "\n".join(lines)
