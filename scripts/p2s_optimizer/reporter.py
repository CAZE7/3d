"""Erzeugt kompakte deutsche Optimierungsberichte (Markdown und JSON)."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .mesh_analyzer import summarize_mesh_analysis_dict
from .profiles import MATERIAL_PRESETS, P2S_PRINTER_SETTINGS_ID, QUALITY_PROFILES

if TYPE_CHECKING:
    from .pipeline import OptimizationResult


def _fmt_bool(value: bool) -> str:
    return "Ja" if value else "Nein"


def _fmt_extents(ext: tuple[float, float, float]) -> str:
    return f"{ext[0]:.2f} × {ext[1]:.2f} × {ext[2]:.2f} mm"


def render_markdown_report(results: list[OptimizationResult]) -> str:
    """Erstellt einen übersichtlichen deutschen Markdown-Optimierungsbericht."""
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = [
        "# Bambu Lab P2S – 3D-Druck-Optimierungsbericht",
        "",
        f"- **Erstellt:** {timestamp}",
        f"- **Zieldrucker:** {P2S_PRINTER_SETTINGS_ID} (Bauraum 256 × 256 × 256 mm)",
        f"- **Verarbeitete Dateien:** {len(results)}",
        "",
    ]

    if not results:
        lines.append("Keine neuen oder unoptimierten `.stl`/`.3mf`/`.step`-Dateien gefunden.")
        lines.append("")
        return "\n".join(lines)

    # Übersichtstabelle
    lines.extend(
        [
            "## Übersicht",
            "",
            "| Quelldatei | Ausgabedatei | Material / Profil | Abmessungen (X×Y×Z) | Wasserdicht | Bauraum | Status |",
            "|---|---|---|---|---|---|---|",
        ]
    )

    for res in results:
        out_label = f"`{res.output_path.name}`" if res.output_path else "*(Dry-Run)*"
        if res.skipped:
            lines.append(
                f"| `{res.input_path.name}` | – | – | – | – | – | Übersprungen ({res.skip_reason}) |"
            )
            continue

        all_watertight = all(a.after.is_watertight for a in res.part_analyses)
        all_fit = all(a.diagnostics.fits_build_volume for a in res.part_analyses)
        ext = res.combined_extents_mm
        status = "OK"
        if res.validation and not res.validation.valid:
            status = "Validierungsfehler"
        elif any(a.diagnostics.warnings_de for a in res.part_analyses):
            status = "OK (mit Hinweisen)"

        lines.append(
            f"| `{res.input_path.name}` | {out_label} | "
            f"{res.material} / {res.quality} | {_fmt_extents(ext)} | "
            f"{_fmt_bool(all_watertight)} | {_fmt_bool(all_fit)} | {status} |"
        )

    lines.append("")

    # Detailsektion pro optimierter Datei
    for res in results:
        if res.skipped:
            continue

        q_prof = QUALITY_PROFILES[res.quality]
        m_pres = MATERIAL_PRESETS[res.material]
        settings = res.project_settings

        lines.extend(
            [
                f"## Modell: `{res.input_path.name}`",
                "",
                f"- **Originaldatei (unverändert erhalten):** `{res.input_path}`",
                f"- **Optimierte Datei:** `{res.output_path}`" if res.output_path else "- **Optimierte Datei:** *(Dry-Run, nicht geschrieben)*",
                f"- **Teilkörper / Objekte:** {len(res.part_analyses)}",
                f"- **Quell-Metadaten (Lizenz / Autor):** "
                f"Lizenz: `{res.source_metadata.get('License', 'nicht angegeben')}`, "
                f"Autor: `{res.source_metadata.get('Designer', 'nicht angegeben')}`",
                "",
                "### Stufe 1: CAD- & Python-Struktur-/Geometrie-Optimierung (DfAM)",
                "",
            ]
        )

        if res.cad_backend_used:
            lines.append(f"- **CAD-Backend:** `{res.cad_backend_used}`")
            for act in res.cad_actions_de:
                lines.append(f"  - {act}")
        if res.hook_report and res.hook_report.discovered:
            hook_status = "Ausgeführt" if res.hook_report.executed else "Übersprungen (Sicherheit / AGENTS.md)"
            lines.append(
                f"- **Per-Modell Python-Hook (`{res.hook_report.hook_path.name if res.hook_report.hook_path else 'optimize.py'}`):** "
                f"**{hook_status}** – {res.hook_report.summary_de}"
            )
        if res.slicer_reinforcement_reasons_de:
            lines.append("- **Automatische 3MF-Strukturverstärkungen:**")
            for reason in res.slicer_reinforcement_reasons_de:
                lines.append(f"  - {reason}")
        if (
            not res.cad_backend_used
            and not (res.hook_report and res.hook_report.discovered)
            and not res.slicer_reinforcement_reasons_de
        ):
            lines.append("- **CAD-/Hook-Vorstufe:** Mesh-Eingabe ohne zusätzliches CAD-Backend/Hook-Skript.")
        lines.append("")

        for idx, analysis in enumerate(res.part_analyses, start=1):
            part_title = res.part_names[idx - 1] if idx - 1 < len(res.part_names) else f"Teil {idx}"
            if len(res.part_analyses) > 1:
                lines.append(f"#### Teil {idx}: `{part_title}`")
                lines.append("")

            b = analysis.before
            a = analysis.after
            d = analysis.diagnostics
            s = analysis.dfam.structural

            lines.extend(
                [
                    "| Kennzahl | Vorher | Nachher |",
                    "|---|---|---|",
                    f"| Vertices / Dreiecke | {b.vertices:,} / {b.faces:,} | {a.vertices:,} / {a.faces:,} |",
                    f"| Wasserdicht (Manifold) | {_fmt_bool(b.is_watertight)} | {_fmt_bool(a.is_watertight)} |",
                    f"| Normalen konsistent | {_fmt_bool(b.is_winding_consistent)} | {_fmt_bool(a.is_winding_consistent)} |",
                    f"| Abmessungen (X×Y×Z) | {_fmt_extents(b.extents_mm)} | {_fmt_extents(a.extents_mm)} |",
                    f"| Volumen / Oberfläche | {b.volume_cm3:.2f} cm³ / {b.area_cm2:.1f} cm² | {a.volume_cm3:.2f} cm³ / {a.area_cm2:.1f} cm² |",
                    f"| Z-Unterkante (min Z) | {b.bounds_min_mm[2]:.2f} mm | {a.bounds_min_mm[2]:.2f} mm |",
                    "",
                    "**DfAM- & Druckbarkeitsdiagnose (P2S):**",
                    f"- Bauraum-Passung (256 × 256 × 256 mm): **{_fmt_bool(d.fits_build_volume)}** "
                    f"(mit {d.brim_width_mm:.0f} mm Brim: **{_fmt_bool(d.fits_with_brim)}**)",
                    f"- Überhangfläche (> 45° / steil > 60°): **{d.overhang_area_pct:.1f} %** ({d.overhang_face_count} Dreiecke) / "
                    f"**{s.steep_overhang_area_pct:.1f} %** ({s.steep_overhang_face_count} Dreiecke) → "
                    f"Stützstrukturen empfohlen: **{_fmt_bool(d.support_recommended)}**",
                    f"- Druckbett-Auflagefläche (Z ≈ 0): **{d.bed_contact_area_mm2:.1f} mm²**",
                    f"- Geschätzte min. Wandstärke: "
                    f"**{f'{d.estimated_min_thickness_mm:.2f} mm' if d.estimated_min_thickness_mm is not None else 'nicht bestimmbar'}** "
                    f"(Dünnwand-Risiko < 0,80 mm: **{_fmt_bool(d.thin_wall_risk)}**)",
                    f"- Kerbspannungsrisiko (scharfe konkave Übergänge > 75°): "
                    f"**{_fmt_bool(s.stress_concentration_risk)}** "
                    f"({s.sharp_concave_edge_count} Kanten, {s.sharp_concave_edge_length_mm:.1f} mm)",
                    f"- Warping-Risiko: **{s.warp_risk_level.upper()}** ({s.warp_risk_reason_de})",
                    "",
                ]
            )

            if analysis.dfam.orientation is not None:
                lines.append(f"**Orientierungsbewertung:** {analysis.dfam.orientation.reason_de}")
                lines.append("")

            if analysis.repairs_applied:
                lines.append("**Durchgeführte Geometrie- & DfAM-Optimierungen:**")
                for rep in analysis.repairs_applied:
                    lines.append(f"- {rep}")
                lines.append("")
            else:
                lines.append("**Durchgeführte Geometrie- & DfAM-Optimierungen:** Keine Geometrie-Korrektur erforderlich.")
                lines.append("")

            if s.structural_recommendations_de:
                lines.append("**Konstruktive / CAD-Empfehlungen (DfAM):**")
                for rec in s.structural_recommendations_de:
                    lines.append(f"- {rec}")
                lines.append("")

            if d.warnings_de:
                lines.append("**Hinweise & Warnungen:**")
                for warn in d.warnings_de:
                    lines.append(f"- {warn}")
                lines.append("")

        # P2S-Druckeinstellungen
        lines.extend(
            [
                "### Stufe 2: Angewendete Bambu Lab P2S Druckeinstellungen (3MF)",
                "",
                f"- **Qualitätsprofil:** `{res.quality}` – {q_prof.label_de} ({q_prof.provenance_de})",
                f"- **Materialprofil:** `{res.material}` – {m_pres.label_de} ({m_pres.provenance_de})",
                "",
                "| Parameter | Wert |",
                "|---|---|",
                f"| Drucker / Düse | `{settings.get('printer_settings_id')}` |",
                f"| Druckplatte | `{settings.get('curr_bed_type')}` |",
                f"| Schichthöhe / 1. Schicht | `{settings.get('layer_height')} mm` / `{settings.get('initial_layer_print_height')} mm` |",
                f"| Wandlinien / Generator | `{settings.get('wall_loops')}` / `{settings.get('wall_generator')}` (Precise Outer Wall: `{settings.get('precise_outer_wall')}`) |",
                f"| Linienbreite Außen / Oberfläche | `{settings.get('outer_wall_line_width')} mm` / `{settings.get('top_surface_line_width')} mm` |",
                f"| Decke / Boden | `{settings.get('top_shell_layers')}` / `{settings.get('bottom_shell_layers')}` Schichten |",
                f"| Infill | `{settings.get('sparse_infill_density')}` `{settings.get('sparse_infill_pattern')}` |",
                f"| Naht / Scarf-Seam | `{settings.get('seam_position')}` / `{settings.get('seam_slope_type')}` |",
                f"| Geschwindigkeit Außenwand / Oberfläche | `{settings.get('outer_wall_speed', ['?'])[0]} mm/s` / `{settings.get('top_surface_speed', ['?'])[0]} mm/s` |",
                f"| Beschleunigung Standard / Außenwand | `{settings.get('default_acceleration', ['?'])[0]} mm/s²` / `{settings.get('outer_wall_acceleration', ['?'])[0]} mm/s²` |",
                f"| Düse / Druckbett | `{settings.get('nozzle_temperature', ['?'])[0]} °C` (1. Schicht `{settings.get('nozzle_temperature_initial_layer', ['?'])[0]} °C`) / `{settings.get('textured_plate_temp', ['?'])[0]} °C` |",
                f"| Bauteilkühlung (Min / Max / Überhang) | `{settings.get('fan_min_speed', ['?'])[0]} %` / `{settings.get('fan_max_speed', ['?'])[0]} %` / `{settings.get('overhang_fan_speed', ['?'])[0]} %` |",
                f"| Brim | `{settings.get('brim_type')}`, `{settings.get('brim_width')} mm` |",
                f"| Stützstrukturen | `{'Aktiviert' if settings.get('enable_support') == '1' else 'Deaktiviert'}` (`{settings.get('support_type')}`, Stil `{settings.get('support_style')}`) |",
                f"| Arc Fitting / Auflösung | `{settings.get('enable_arc_fitting')}` / `{settings.get('resolution')} mm` |",
                "",
            ]
        )

        if res.validation is not None:
            v_status = "Bestanden" if res.validation.valid else "Fehlgeschlagen"
            lines.append(f"### 3MF-Validierung: **{v_status}**")
            lines.append("")
            if res.validation.errors:
                for err in res.validation.errors:
                    lines.append(f"- Fehler: {err}")
            if res.validation.warnings:
                for warn in res.validation.warnings:
                    lines.append(f"- Hinweis: {warn}")
            if not res.validation.errors and not res.validation.warnings:
                lines.append("- Archiv-Integrität, XML-Struktur, Geometrie und P2S-Profil vollständig verifiziert.")
            lines.append("")

    return "\n".join(lines)


def render_json_report(results: list[OptimizationResult]) -> str:
    """Erstellt einen maschinenlesbaren JSON-Bericht."""
    payload: list[dict[str, Any]] = []
    for res in results:
        entry: dict[str, Any] = {
            "input_path": str(res.input_path),
            "output_path": str(res.output_path) if res.output_path else None,
            "material": res.material,
            "quality": res.quality,
            "skipped": res.skipped,
            "skip_reason": res.skip_reason,
            "source_metadata": res.source_metadata,
            "cad_backend_used": res.cad_backend_used,
            "cad_actions_de": res.cad_actions_de,
            "hook_report": (
                {
                    "hook_path": str(res.hook_report.hook_path) if res.hook_report.hook_path else None,
                    "discovered": res.hook_report.discovered,
                    "executed": res.hook_report.executed,
                    "skipped_for_security": res.hook_report.skipped_for_security,
                    "summary_de": res.hook_report.summary_de,
                }
                if res.hook_report is not None
                else None
            ),
            "slicer_reinforcements": res.slicer_reinforcements,
            "slicer_reinforcement_reasons_de": res.slicer_reinforcement_reasons_de,
            "parts": [
                {
                    "name": res.part_names[i] if i < len(res.part_names) else f"part_{i + 1}",
                    **summarize_mesh_analysis_dict(a),
                }
                for i, a in enumerate(res.part_analyses)
            ],
            "validation": (
                {
                    "valid": res.validation.valid,
                    "errors": res.validation.errors,
                    "warnings": res.validation.warnings,
                    "summary": res.validation.summary,
                }
                if res.validation
                else None
            ),
        }
        payload.append(entry)
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
