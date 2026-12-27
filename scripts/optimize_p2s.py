#!/usr/bin/env python3
"""CLI für die automatisierte Bambu Lab P2S 3D-Druck-Optimierungspipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ermöglicht direkten Aufruf via `python3 scripts/optimize_p2s.py`
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from p2s_optimizer.cad_backend import CadOptions
from p2s_optimizer.dfam_optimizer import DfamConfig
from p2s_optimizer.pipeline import optimize_path
from p2s_optimizer.profiles import MATERIAL_PRESETS, QUALITY_PROFILES
from p2s_optimizer.reporter import render_json_report, render_markdown_report
from p2s_optimizer.threemf_io import validate_3mf


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="optimize_p2s.py",
        description=(
            "Optimiert .stl-, .3mf- und .step/.stp-Dateien automatisch (DfAM-Geometrie-/"
            "Strukturoptimierung + Industriequalität-3MF) für den Bambu Lab P2S "
            "(0,4 mm Düse, 256×256×256 mm Bauraum)."
        ),
    )
    parser.add_argument(
        "targets",
        nargs="+",
        type=Path,
        help="Einzelne .stl/.3mf/.step-Datei(en) oder Verzeichnis(se) (z. B. models/).",
    )
    parser.add_argument(
        "--material",
        choices=sorted(MATERIAL_PRESETS.keys()),
        default="ABS",
        help="Material-Preset für den P2S (Standard: ABS, referenzgeprüft).",
    )
    parser.add_argument(
        "--quality",
        choices=sorted(QUALITY_PROFILES.keys()),
        default="industrial",
        help="Qualitätsprofil: industrial (0,12 mm, Standard) oder standard (0,20 mm).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Expliziter Ausgabepfad für eine einzelne Eingabedatei (niemals identisch mit Eingabe).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Zielverzeichnis für erzeugte .3mf-Dateien (Standard: neben der Quelldatei).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Pfad für den deutschen Markdown-Optimierungsbericht.",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Pfad für einen maschinenlesbaren JSON-Bericht.",
    )
    parser.add_argument(
        "--auto-orient",
        action="store_true",
        help="Intelligente DfAM-Druckorientierung (planare Basisflächen, konvexe Hülle, Überhänge).",
    )
    parser.add_argument(
        "--no-flatten-base",
        action="store_true",
        help="Deaktiviert die automatische Basis-Planarisierung nahe Z = 0.",
    )
    parser.add_argument(
        "--smooth-mesh",
        action="store_true",
        help="Wendet volumen-erhaltendes Taubin-Smoothing mit Maßhaltigkeitsprüfung an.",
    )
    parser.add_argument(
        "--shrinkage-xy",
        type=float,
        default=0.0,
        help="Optionale geometrische XY-Schrumpfungskompensation in Prozent (z. B. 0.5 für +0,5 %%).",
    )
    parser.add_argument(
        "--shrinkage-z",
        type=float,
        default=0.0,
        help="Optionale geometrische Z-Schrumpfungskompensation in Prozent (z. B. 0.2).",
    )
    parser.add_argument(
        "--hole-compensation",
        type=float,
        default=0.0,
        help="Optionale Bambu-Studio Bohrungskompensation (`xy_hole_compensation`) in mm (z. B. 0.1).",
    )
    parser.add_argument(
        "--no-structural-reinforcement",
        action="store_true",
        help="Deaktiviert automatische 3MF-Strukturverstärkungen (Wandlinien/Gyroid/Brim).",
    )
    parser.add_argument(
        "--cad-fillet",
        type=float,
        default=0.0,
        help="Optionaler CAD-Verrundungsradius (mm) für .step/.stp-Eingaben (erfordert cadquery/build123d).",
    )
    parser.add_argument(
        "--cad-chamfer",
        type=float,
        default=0.0,
        help="Optionale CAD-Bodenfase (mm) für .step/.stp-Eingaben gegen Elefantenfuß.",
    )
    parser.add_argument(
        "--allow-model-hooks",
        action="store_true",
        help=(
            "Explizite Freigabe zur Ausführung modellspezifischer `optimize.py`-Hooks "
            "(Standard: deaktiviert gemäß AGENTS.md)."
        ),
    )
    parser.add_argument(
        "--supports",
        choices=("auto", "on", "off"),
        default="auto",
        help="Stützstrukturen: auto (bei Überhängen > 1 %%), on oder off (Standard: auto).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Nur analysieren und Bericht erzeugen, ohne .3mf-Dateien zu schreiben.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bestehende *_optimiert.3mf-Zieldatei neu erzeugen (Originale werden nie überschrieben).",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validiert angegebene .3mf-Dateien auf Archiv-Integrität, Geometrie und P2S-Profil.",
    )
    return parser


def _run_validate_only(targets: list[Path]) -> int:
    files: list[Path] = []
    for t in targets:
        if t.is_dir():
            files.extend(sorted(p for p in t.rglob("*.3mf") if p.is_file()))
        else:
            files.append(t)

    if not files:
        print("Keine .3mf-Dateien zur Validierung gefunden.", file=sys.stderr)
        return 1

    all_ok = True
    for f in files:
        res = validate_3mf(f)
        status = "OK" if res.valid else "FEHLER"
        print(f"[{status}] {f}")
        for err in res.errors:
            print(f"  - Fehler: {err}", file=sys.stderr)
        for warn in res.warnings:
            print(f"  - Hinweis: {warn}")
        if not res.valid:
            all_ok = False
    return 0 if all_ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.validate_only:
        return _run_validate_only(args.targets)

    if args.output is not None and len(args.targets) > 1:
        parser.error("--output kann nur mit genau einer Eingabedatei verwendet werden.")

    dfam_config = DfamConfig(
        auto_orient=args.auto_orient,
        flatten_base=not args.no_flatten_base,
        smooth_mesh=args.smooth_mesh,
        shrinkage_compensation_xy_pct=args.shrinkage_xy,
        shrinkage_compensation_z_pct=args.shrinkage_z,
        xy_hole_compensation_mm=args.hole_compensation,
        structural_reinforcement=not args.no_structural_reinforcement,
    )
    cad_options = CadOptions(
        fillet_radius_mm=args.cad_fillet,
        base_chamfer_mm=args.cad_chamfer,
    )

    all_results = []
    for target in args.targets:
        results = optimize_path(
            target,
            material=args.material,
            quality=args.quality,
            output_dir=args.output_dir,
            explicit_output=args.output,
            auto_orient=args.auto_orient,
            supports=args.supports,
            dry_run=args.dry_run,
            force=args.force,
            dfam_config=dfam_config,
            cad_options=cad_options,
            allow_model_hooks=args.allow_model_hooks,
        )
        all_results.extend(results)

    md_report = render_markdown_report(all_results)
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(md_report, encoding="utf-8")
    else:
        print(md_report)

    if args.json_report is not None:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(render_json_report(all_results), encoding="utf-8")

    # Fehlercode zurückgeben, falls eine Validierung fehlgeschlagen ist
    has_validation_error = any(
        r.validation is not None and not r.validation.valid for r in all_results if not r.skipped
    )
    return 1 if has_validation_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
