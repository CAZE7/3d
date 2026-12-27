"""Structured Markdown and JSON reporting for CI job summaries and CLI output."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .compliance_checker import ComplianceResult
from .mesh_validator import MeshValidationResult
from .profile_validator import ProfileValidationResult


@dataclass
class FileAuditRecord:
    """Combined geometry, profile, and compliance audit for a single model file."""

    path: str
    mesh: Optional[MeshValidationResult]
    profile: Optional[ProfileValidationResult]
    compliance: ComplianceResult

    @property
    def passed(self) -> bool:
        mesh_ok = self.mesh.passed if self.mesh is not None else True
        profile_ok = self.profile.passed if self.profile is not None else True
        return mesh_ok and profile_ok and self.compliance.passed


def _status_badge(ok: Optional[bool]) -> str:
    if ok is None:
        return "N/A"
    return "PASS" if ok else "FAIL"


def render_markdown_report(records: List[FileAuditRecord]) -> str:
    """Render a concise, actionable Markdown report suitable for $GITHUB_STEP_SUMMARY."""
    total = len(records)
    passed_count = sum(1 for r in records if r.passed)
    models_tree_records = [r for r in records if r.compliance.in_models_tree]
    folder_ok = sum(1 for r in models_tree_records if r.compliance.folder_compliant)

    lines: List[str] = [
        "# Bambu Lab P2S Geometry & Compliance Report",
        "",
        f"- **Models audited:** {total}",
        f"- **Overall passing:** {passed_count}/{total}",
    ]
    if models_tree_records:
        lines.append(
            f"- **Folder structure compliance (`models/<kategorie>/<modellname>/`):** "
            f"{folder_ok}/{len(models_tree_records)}"
        )

    lines.extend(
        [
            "",
            "## Summary",
            "",
            "| File | Mesh | P2S ABS Profile | Compliance | Dimensions (mm) | Watertight | Overhang >45° / >60° |",
            "|---|---|---|---|---|---|---|",
        ]
    )

    for rec in records:
        mesh_status = _status_badge(rec.mesh.passed if rec.mesh is not None else None)
        prof_status = _status_badge(rec.profile.passed if rec.profile is not None else None)
        comp_status = _status_badge(rec.compliance.passed)
        if rec.mesh is not None:
            dx, dy, dz = rec.mesh.metrics.max_plate_dimensions_mm
            dims_str = f"{dx:.1f} × {dy:.1f} × {dz:.1f}"
            wt_str = "Yes" if rec.mesh.metrics.is_watertight else "No"
            oh_str = (
                f"{rec.mesh.metrics.overhang_45_ratio * 100:.1f}% / "
                f"{rec.mesh.metrics.overhang_60_ratio * 100:.1f}%"
            )
        else:
            dims_str = "—"
            wt_str = "—"
            oh_str = "—"
        lines.append(
            f"| `{rec.path}` | {mesh_status} | {prof_status} | {comp_status} | "
            f"{dims_str} | {wt_str} | {oh_str} |"
        )

    lines.append("")
    lines.append("## Details")
    lines.append("")

    for rec in records:
        overall = "PASS" if rec.passed else "FAIL"
        lines.append(f"### `{rec.path}` — {overall}")
        lines.append("")

        if rec.mesh is not None:
            m = rec.mesh.metrics
            lines.append(
                f"- **Mesh:** triangles={m.triangle_count}, vertices={m.vertex_count}, "
                f"plates={m.plate_count}, watertight={m.is_watertight}, "
                f"non_manifold_edges={m.non_manifold_edge_count}, "
                f"degenerate_triangles={m.degenerate_triangle_count}, "
                f"fits_256mm={m.fits_build_volume}, "
                f"bed_contact_area={m.bed_contact_area_mm2:.2f} mm², "
                f"overhang_45={m.overhang_45_ratio * 100:.1f}%, "
                f"overhang_60={m.overhang_60_ratio * 100:.1f}%"
            )
            for err in rec.mesh.errors:
                lines.append(f"  - ❌ **Mesh Error:** {err}")
            for warn in rec.mesh.warnings:
                lines.append(f"  - ⚠️ **Mesh Warning:** {warn}")

        if rec.profile is not None:
            lines.append(f"- **P2S ABS Profile:** {_status_badge(rec.profile.passed)}")
            for chk in rec.profile.checks:
                icon = "✅" if chk.passed else "❌"
                lines.append(
                    f"  - {icon} `{chk.key}`: actual=`{chk.actual}` (expected `{chk.expected}`)"
                )
            for err in rec.profile.errors:
                if not any(err.startswith(f"{c.key}:") for c in rec.profile.checks):
                    lines.append(f"  - ❌ **Profile Error:** {err}")
            for warn in rec.profile.warnings:
                lines.append(f"  - ⚠️ **Profile Warning:** {warn}")

        c = rec.compliance
        lines.append(
            f"- **Compliance:** {_status_badge(c.passed)} "
            f"(size={c.size_bytes / (1024 * 1024):.2f} MB, "
            f"author={c.author_status}, license={c.license_status})"
        )
        for err in c.errors:
            lines.append(f"  - ❌ **Compliance Error:** {err}")
        for warn in c.warnings:
            lines.append(f"  - ⚠️ **Compliance Warning:** {warn}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_json_report(records: List[FileAuditRecord]) -> str:
    """Serialize audit records to JSON."""
    payload: List[Dict[str, Any]] = []
    for rec in records:
        item: Dict[str, Any] = {
            "path": rec.path,
            "passed": rec.passed,
            "mesh": _serialize_dataclass(rec.mesh) if rec.mesh is not None else None,
            "profile": _serialize_dataclass(rec.profile) if rec.profile is not None else None,
            "compliance": _serialize_dataclass(rec.compliance),
        }
        payload.append(item)
    return json.dumps(payload, indent=2) + "\n"


def _serialize_dataclass(obj: Any) -> Any:
    raw = asdict(obj)
    return _convert_paths(raw)


def _convert_paths(val: Any) -> Any:
    if isinstance(val, Path):
        return str(val)
    if isinstance(val, dict):
        return {k: _convert_paths(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_convert_paths(v) for v in val]
    return val
