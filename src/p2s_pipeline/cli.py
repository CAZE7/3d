"""Command-line interface for the Bambu Lab P2S geometry and compliance pipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from .builder import DEFAULT_PROFILE_PATH, build_p2s_3mf
from .compliance_checker import check_compliance, discover_model_files
from .mesh_validator import validate_mesh
from .profile_validator import validate_profile
from .report import FileAuditRecord, render_json_report, render_markdown_report


def audit_paths(
    targets: Sequence[Path],
    repo_root: Path,
) -> List[FileAuditRecord]:
    """Run mesh, 3MF profile, and repository compliance checks across targets."""
    files = discover_model_files(targets)
    records: List[FileAuditRecord] = []
    resolved_root = repo_root.resolve()

    for file_path in files:
        suffix = file_path.suffix.lower()
        mesh_res = validate_mesh(file_path) if suffix in {".stl", ".3mf"} else None
        profile_res = validate_profile(file_path) if suffix == ".3mf" else None
        compliance_res = check_compliance(file_path, repo_root=resolved_root)

        try:
            display_path = file_path.resolve().relative_to(resolved_root).as_posix()
        except ValueError:
            display_path = str(file_path)

        records.append(
            FileAuditRecord(
                path=display_path,
                mesh=mesh_res,
                profile=profile_res,
                compliance=compliance_res,
            )
        )
    return records


def _cmd_validate(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    targets = [Path(t) for t in args.targets]
    records = audit_paths(targets, repo_root=repo_root)

    if not records:
        print("No supported 3D model files found to validate.", file=sys.stderr)
        return 0

    markdown = render_markdown_report(records)
    print(markdown)

    if args.markdown_out:
        out_md = Path(args.markdown_out)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(markdown, encoding="utf-8")

    if args.json_out:
        out_json = Path(args.json_out)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(render_json_report(records), encoding="utf-8")

    all_passed = all(r.passed for r in records)
    if args.report_only:
        return 0
    return 0 if all_passed else 1


def _cmd_build(args: argparse.Namespace) -> int:
    result = build_p2s_3mf(
        input_stl=Path(args.input_stl),
        output_3mf=Path(args.output) if args.output else None,
        profile_path=Path(args.profile) if args.profile else DEFAULT_PROFILE_PATH,
        overwrite=args.force,
    )
    dx, dy, dz = result.dimensions_mm
    print(
        f"Created {result.output_3mf} from {result.input_stl} "
        f"(triangles={result.triangle_count}, vertices={result.vertex_count}, "
        f"dimensions={dx:.2f}x{dy:.2f}x{dz:.2f} mm, profile={result.profile_path.name})"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="p2s-pipeline",
        description="Bambu Lab P2S geometry, ABS profile, compliance validator, and 3MF packager.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser(
        "validate",
        help="Validate STL/3MF mesh geometry, P2S ABS profiles, and repository compliance.",
    )
    p_val.add_argument(
        "targets",
        nargs="+",
        help="Model files or directories to validate (e.g. models).",
    )
    p_val.add_argument(
        "--repo-root",
        default=".",
        help="Repository root directory for layout compliance checks (default: current directory).",
    )
    p_val.add_argument(
        "--markdown-out",
        help="Optional path to write the Markdown summary report.",
    )
    p_val.add_argument(
        "--json-out",
        help="Optional path to write the JSON audit report.",
    )
    p_val.add_argument(
        "--report-only",
        action="store_true",
        help="Always exit 0 after generating the report (useful for full-repo audit summaries).",
    )
    p_val.set_defaults(func=_cmd_validate)

    p_bld = sub.add_parser(
        "build",
        help="Non-destructively wrap an input STL into a Bambu Lab P2S ABS 3MF archive.",
    )
    p_bld.add_argument("input_stl", help="Path to the input .stl file (never modified).")
    p_bld.add_argument(
        "--output",
        "-o",
        help="Output .3mf path (default: <input_stem>_P2S_ABS.3mf alongside input).",
    )
    p_bld.add_argument(
        "--profile",
        help="Path to a JSON P2S profile template (default: profiles/bambu_p2s_abs_v1.json).",
    )
    p_bld.add_argument(
        "--force",
        action="store_true",
        help="Overwrite output .3mf if it already exists (never overwrites input STL).",
    )
    p_bld.set_defaults(func=_cmd_build)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
