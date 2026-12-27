"""Command-line interface for the automated DFM geometry analyzer."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .analyzer import analyze_path
from .reporting import to_json, to_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dfm-analyzer",
        description="Automated DFM geometry analyzer for .3mf and .stl 3D print models.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="models",
        help="Path to a .3mf/.stl file or directory to analyze (default: models).",
    )
    parser.add_argument(
        "--config",
        default="dfm-config.json",
        help="Path to DFM JSON configuration file (default: dfm-config.json if present).",
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="Override printer/material profile name from config (e.g. p2s_abs, p2s_pla).",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json", "none"),
        default="markdown",
        help="Format to print to stdout (default: markdown).",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to write the JSON report.",
    )
    parser.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write the Markdown report.",
    )
    parser.add_argument(
        "--fail-on-warn",
        action="store_true",
        help="Exit non-zero on WARN status in addition to FAIL.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config_path: str | None = args.config
    if config_path == "dfm-config.json" and not Path(config_path).is_file():
        config_path = None

    try:
        report = analyze_path(
            target=args.target,
            config_path=config_path,
            profile_name=args.profile,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    json_text = to_json(report)
    md_text = to_markdown(report)

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json_text, encoding="utf-8")

    if args.markdown_out:
        out_p = Path(args.markdown_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md_text, encoding="utf-8")

    if args.format == "markdown":
        sys.stdout.write(md_text)
    elif args.format == "json":
        sys.stdout.write(json_text)

    if report.status == "FAIL":
        return 1
    if args.fail_on_warn and report.status == "WARN":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
