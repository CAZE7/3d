#!/usr/bin/env python3
"""Compliance linter for the CAZE7/3d 3D-print model repository.

Enforces repository rules defined in AGENTS.md, README.md, models/README.md,
and MODEL_TEMPLATE.md using only the Python standard library:
  1. Folder structure: models/<kategorie>/<modellname>/ with lowercase ASCII,
     digits, and hyphens for directory names; no flat model files under models/
     or models/<kategorie>/.
  2. URL-safe filenames matching ^[A-Za-z0-9._-]+$ (no spaces, no dotfiles).
  3. Per-model README.md containing required sections (## Dateien,
     ## Druckhinweise, ## Herkunft und Lizenz) and a non-empty, verified,
     non-restricted '- Lizenz:' entry.
  4. Embedded .3mf metadata license screening on 3D/3dmodel.model against
     restricted licenses (including MakerWorld's Standard Digital File License).
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

DIR_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FILE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

REQUIRED_README_SECTIONS = (
    "## Dateien",
    "## Druckhinweise",
    "## Herkunft und Lizenz",
)

LICENSE_LINE_RE = re.compile(
    r"^\s*-\s*(?:\*\*)?Lizenz(?:\*\*)?\s*:\s*(.*)$",
    re.IGNORECASE,
)

UNVERIFIED_LICENSE_VALUES = {
    "",
    "-",
    "n/a",
    "none",
    "nicht angegeben",
    "tbd",
    "todo",
    "unbekannt",
    "unknown",
    "unklar",
}

RESTRICTED_LICENSE_PATTERNS = (
    "standard digital file license",
    "all rights reserved",
    "no redistribution",
    "private use only",
    "personal use only",
)


@dataclass(frozen=True)
class LintIssue:
    path: str
    rule: str
    message: str

    def format(self) -> str:
        return f"[{self.rule}] {self.path}: {self.message}"


def _rel(path: Path, repo_root: Path) -> str:
    try:
        return path.relative_to(repo_root).as_posix()
    except ValueError:
        return path.as_posix()


def _find_restricted_license(value: str) -> str | None:
    lowered = " ".join(value.lower().split())
    for pattern in RESTRICTED_LICENSE_PATTERNS:
        if pattern in lowered:
            return pattern
    return None


def _check_filename(path: Path, repo_root: Path) -> list[LintIssue]:
    issues: list[LintIssue] = []
    name = path.name
    rel_path = _rel(path, repo_root)
    if name.startswith(".") or ".." in name or not FILE_NAME_RE.match(name):
        issues.append(
            LintIssue(
                path=rel_path,
                rule="filename",
                message=(
                    f"Filename '{name}' is not URL-safe. Use only ASCII letters, "
                    "digits, dots, underscores, and hyphens ([A-Za-z0-9._-]+) "
                    "with no spaces and no leading dot."
                ),
            )
        )
    return issues


def _check_readme(readme_path: Path, repo_root: Path) -> list[LintIssue]:
    issues: list[LintIssue] = []
    rel_path = _rel(readme_path, repo_root)
    try:
        content = readme_path.read_text(encoding="utf-8")
    except OSError as exc:
        return [
            LintIssue(
                path=rel_path,
                rule="readme",
                message=f"Could not read README.md: {exc}",
            )
        ]

    lines = content.splitlines()
    headings = {line.strip() for line in lines if line.lstrip().startswith("## ")}

    for section in REQUIRED_README_SECTIONS:
        if section not in headings:
            issues.append(
                LintIssue(
                    path=rel_path,
                    rule="readme-section",
                    message=(
                        f"Missing required section '{section}'. "
                        "Use MODEL_TEMPLATE.md as a template."
                    ),
                )
            )

    # Extract '- Lizenz:' line inside '## Herkunft und Lizenz' section.
    in_license_section = False
    license_value: str | None = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            in_license_section = stripped == "## Herkunft und Lizenz"
            continue
        if in_license_section:
            match = LICENSE_LINE_RE.match(line)
            if match:
                license_value = match.group(1).strip()
                break

    if license_value is None:
        issues.append(
            LintIssue(
                path=rel_path,
                rule="readme-license",
                message=(
                    "Missing '- Lizenz:' entry under '## Herkunft und Lizenz'. "
                    "Document a verified public redistribution license."
                ),
            )
        )
    else:
        normalized = license_value.strip("`* ").lower()
        if normalized in UNVERIFIED_LICENSE_VALUES:
            issues.append(
                LintIssue(
                    path=rel_path,
                    rule="readme-license",
                    message=(
                        f"License value '{license_value}' is empty or unverified. "
                        "Only publish models with a verified public redistribution license."
                    ),
                )
            )
        else:
            restricted = _find_restricted_license(license_value)
            if restricted is not None:
                issues.append(
                    LintIssue(
                        path=rel_path,
                        rule="readme-license",
                        message=(
                            f"Restricted license '{license_value}' (matches '{restricted}') "
                            "is not permitted in this public repository."
                        ),
                    )
                )

    return issues


def _extract_3mf_metadata(archive_path: Path) -> dict[str, str]:
    """Safely inspect 3D/3dmodel.model metadata tags as untrusted XML data."""
    metadata: dict[str, str] = {}
    with zipfile.ZipFile(archive_path, "r") as zf:
        model_member = None
        for name in zf.namelist():
            if name.lower() == "3d/3dmodel.model":
                model_member = name
                break
        if model_member is None:
            return metadata

        with zf.open(model_member, "r") as stream:
            for _event, elem in ET.iterparse(stream, events=("end",)):
                local_tag = elem.tag.rsplit("}", 1)[-1]
                if local_tag == "metadata":
                    key = elem.attrib.get("name", "").strip()
                    if key:
                        metadata[key] = (elem.text or "").strip()
                # Free parsed subtrees to keep memory usage low on large meshes.
                if local_tag in ("metadata", "vertex", "triangle", "mesh", "object"):
                    elem.clear()
    return metadata


def _check_3mf_license(file_path: Path, repo_root: Path) -> list[LintIssue]:
    issues: list[LintIssue] = []
    rel_path = _rel(file_path, repo_root)
    try:
        metadata = _extract_3mf_metadata(file_path)
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
        return [
            LintIssue(
                path=rel_path,
                rule="3mf-parse",
                message=f"Failed to parse .3mf archive or 3D/3dmodel.model XML: {exc}",
            )
        ]

    for key, value in metadata.items():
        if key.lower() in ("license", "copyright") and value:
            restricted = _find_restricted_license(value)
            if restricted is not None:
                issues.append(
                    LintIssue(
                        path=rel_path,
                        rule="3mf-license",
                        message=(
                            f"Embedded 3MF metadata '{key}' contains restricted license "
                            f"'{value}' (matches '{restricted}'). Remove this file from "
                            "the public repository unless redistribution is permitted."
                        ),
                    )
                )
    return issues


def lint_repository(repo_root: Path) -> list[LintIssue]:
    issues: list[LintIssue] = []
    models_dir = repo_root / "models"

    if not models_dir.is_dir():
        return [
            LintIssue(
                path="models",
                rule="layout",
                message="Repository is missing the required 'models/' directory.",
            )
        ]

    for entry in sorted(models_dir.iterdir(), key=lambda p: p.name):
        if entry.is_file():
            if entry.name == "README.md":
                continue
            issues.append(
                LintIssue(
                    path=_rel(entry, repo_root),
                    rule="layout",
                    message=(
                        "Flat file found directly under 'models/'. Move it into "
                        "'models/<kategorie>/<modellname>/' with a per-model README.md."
                    ),
                )
            )
            issues.extend(_check_filename(entry, repo_root))
            if entry.suffix.lower() == ".3mf":
                issues.extend(_check_3mf_license(entry, repo_root))
            continue

        if not entry.is_dir():
            continue

        # Level 1: <kategorie>
        if not DIR_NAME_RE.match(entry.name):
            issues.append(
                LintIssue(
                    path=_rel(entry, repo_root),
                    rule="dir-name",
                    message=(
                        f"Category directory '{entry.name}' must use lowercase ASCII "
                        "letters, digits, and hyphens only (e.g. 'fahrzeug', 'haushalt')."
                    ),
                )
            )

        category_children = sorted(entry.iterdir(), key=lambda p: p.name)
        model_dirs = [p for p in category_children if p.is_dir()]
        category_files = [p for p in category_children if p.is_file()]

        for stray_file in category_files:
            issues.append(
                LintIssue(
                    path=_rel(stray_file, repo_root),
                    rule="layout",
                    message=(
                        f"File sits directly under category '{entry.name}/'. "
                        "Move it into 'models/<kategorie>/<modellname>/'."
                    ),
                )
            )
            issues.extend(_check_filename(stray_file, repo_root))
            if stray_file.suffix.lower() == ".3mf":
                issues.extend(_check_3mf_license(stray_file, repo_root))

        if not model_dirs and not category_files:
            issues.append(
                LintIssue(
                    path=_rel(entry, repo_root),
                    rule="layout",
                    message=f"Category directory '{entry.name}/' is empty.",
                )
            )

        # Level 2: <modellname>
        for model_dir in model_dirs:
            if not DIR_NAME_RE.match(model_dir.name):
                issues.append(
                    LintIssue(
                        path=_rel(model_dir, repo_root),
                        rule="dir-name",
                        message=(
                            f"Model directory '{model_dir.name}' must use lowercase ASCII "
                            "letters, digits, and hyphens only."
                        ),
                    )
                )

            readme_path = model_dir / "README.md"
            if not readme_path.is_file():
                issues.append(
                    LintIssue(
                        path=_rel(model_dir, repo_root),
                        rule="readme-missing",
                        message=(
                            "Missing per-model 'README.md'. Copy MODEL_TEMPLATE.md "
                            "and document files, print notes, origin, and license."
                        ),
                    )
                )
            else:
                issues.extend(_check_readme(readme_path, repo_root))

            # Validate all files inside the model directory.
            for item in sorted(model_dir.rglob("*"), key=lambda p: p.as_posix()):
                if item.is_dir():
                    if not DIR_NAME_RE.match(item.name):
                        issues.append(
                            LintIssue(
                                path=_rel(item, repo_root),
                                rule="dir-name",
                                message=(
                                    f"Subdirectory '{item.name}' must use lowercase ASCII "
                                    "letters, digits, and hyphens only."
                                ),
                            )
                        )
                    continue

                if item.is_file():
                    issues.extend(_check_filename(item, repo_root))
                    if item.suffix.lower() == ".3mf":
                        issues.extend(_check_3mf_license(item, repo_root))

    return issues


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Lint CAZE7/3d model folder structure, filenames, READMEs, and .3mf licenses."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Path to the repository root (defaults to parent of scripts/).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    issues = lint_repository(args.root.resolve())
    if issues:
        print(f"Found {len(issues)} compliance issue(s):", file=sys.stderr)
        for issue in issues:
            print(f"  - {issue.format()}", file=sys.stderr)
        return 1

    print("All model compliance checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
