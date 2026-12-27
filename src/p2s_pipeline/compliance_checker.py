"""Repository layout, naming, README, size, and 3MF packaging compliance checker."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

MODEL_EXTENSIONS = {".stl", ".3mf", ".step", ".stp", ".obj"}
URL_SAFE_RE = re.compile(r"^[A-Za-z0-9._-]+$")

GITHUB_WARN_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
GITHUB_MAX_SIZE_BYTES = 100 * 1024 * 1024  # 100 MB

REQUIRED_README_SECTIONS = (
    "## Dateien",
    "## Druckhinweise",
    "## Herkunft und Lizenz",
)

_AUTHOR_RE = re.compile(r"^[ \t]*-[ \t]*Autor[ \t]*:[ \t]*(.*)$", re.IGNORECASE | re.MULTILINE)
_LICENSE_RE = re.compile(r"^[ \t]*-[ \t]*Lizenz[ \t]*:[ \t]*(.*)$", re.IGNORECASE | re.MULTILINE)


@dataclass
class ComplianceResult:
    """Compliance check outcome for a single model file."""

    path: Path
    in_models_tree: bool
    folder_compliant: bool
    filename_url_safe: bool
    readme_present: bool
    readme_compliant: bool
    author_status: str  # "specified" or "unknown (nicht angegeben)"
    license_status: str  # "specified" or "unknown (nicht angegeben)"
    size_bytes: int
    has_3mf_packaging: Optional[bool]  # None for non-STL files
    passed: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class RepoComplianceSummary:
    """Aggregate compliance metrics across a set of model files."""

    total_models: int
    folder_compliant_count: int
    passed_count: int
    results: List[ComplianceResult] = field(default_factory=list)


def _check_model_readme(readme_path: Path) -> tuple[bool, bool, str, str, List[str], List[str]]:
    """Inspect a model README.md against MODEL_TEMPLATE.md without inventing metadata."""
    errors: List[str] = []
    warnings: List[str] = []

    if not readme_path.is_file():
        errors.append(
            f"Missing model README.md at '{readme_path.name}' matching MODEL_TEMPLATE.md."
        )
        return (
            False,
            False,
            "unknown (nicht angegeben)",
            "unknown (nicht angegeben)",
            errors,
            warnings,
        )

    text = readme_path.read_text(encoding="utf-8", errors="replace")
    missing_sections = [sec for sec in REQUIRED_README_SECTIONS if sec not in text]
    if missing_sections:
        errors.append(
            f"Model README.md is missing required MODEL_TEMPLATE.md section(s): "
            f"{', '.join(missing_sections)}."
        )

    author_match = _AUTHOR_RE.search(text)
    author_val = author_match.group(1).strip() if author_match else ""
    if not author_val:
        author_status = "unknown (nicht angegeben)"
        warnings.append("Metadata 'Autor' is missing or empty; flagged as unknown (nicht angegeben).")
    else:
        author_status = "specified"

    license_match = _LICENSE_RE.search(text)
    license_val = license_match.group(1).strip() if license_match else ""
    if not license_val:
        license_status = "unknown (nicht angegeben)"
        warnings.append("Metadata 'Lizenz' is missing or empty; flagged as unknown (nicht angegeben).")
    else:
        license_status = "specified"

    return (
        True,
        len(missing_sections) == 0,
        author_status,
        license_status,
        errors,
        warnings,
    )


def _has_sibling_3mf(stl_path: Path) -> bool:
    """Check whether a raw STL file has a corresponding P2S/3MF variant in the same directory."""
    stem_lower = stl_path.stem.lower()
    for sibling in stl_path.parent.iterdir():
        if sibling.is_file() and sibling.suffix.lower() == ".3mf":
            sib_stem = sibling.stem.lower()
            if sib_stem == stem_lower or sib_stem.startswith(f"{stem_lower}_") or sib_stem.startswith(f"{stem_lower}-"):
                return True
    return False


def check_compliance(
    path: Path,
    repo_root: Optional[Path] = None,
) -> ComplianceResult:
    """Check layout, URL-safe naming, model README, file size, and 3MF packaging rules."""
    file_path = Path(path).resolve()
    root = Path(repo_root).resolve() if repo_root is not None else Path.cwd().resolve()
    models_root = root / "models"

    errors: List[str] = []
    warnings: List[str] = []

    size_bytes = file_path.stat().st_size if file_path.exists() else 0
    if size_bytes >= GITHUB_MAX_SIZE_BYTES:
        errors.append(
            f"File size ({size_bytes / (1024 * 1024):.1f} MB) exceeds GitHub 100 MB hard limit."
        )
    elif size_bytes >= GITHUB_WARN_SIZE_BYTES:
        warnings.append(
            f"File size ({size_bytes / (1024 * 1024):.1f} MB) exceeds GitHub 50 MB warning threshold."
        )

    filename_url_safe = bool(URL_SAFE_RE.fullmatch(file_path.name))
    if not filename_url_safe:
        errors.append(
            f"Filename {file_path.name!r} is not URL-safe (only [A-Za-z0-9._-] allowed; no spaces)."
        )

    # Determine whether the file lives inside <repo_root>/models/
    try:
        rel_models = file_path.relative_to(models_root)
        in_models_tree = True
    except ValueError:
        rel_models = None
        in_models_tree = False

    folder_compliant = True
    readme_present = True
    readme_compliant = True
    author_status = "not applicable"
    license_status = "not applicable"
    has_3mf_packaging: Optional[bool] = None

    if in_models_tree and rel_models is not None:
        parts = rel_models.parts
        # Expected: models/<kategorie>/<modellname>/<file> (at least 3 parts under models/)
        if len(parts) < 3:
            folder_compliant = False
            errors.append(
                f"File 'models/{rel_models.as_posix()}' violates required "
                "'models/<kategorie>/<modellname>/' folder structure."
            )
            readme_present = False
            readme_compliant = False
            author_status = "unknown (nicht angegeben)"
            license_status = "unknown (nicht angegeben)"
            errors.append(
                "Missing model-specific README.md matching MODEL_TEMPLATE.md "
                "(file is not inside a models/<kategorie>/<modellname>/ directory)."
            )
        else:
            category, model_name = parts[0], parts[1]
            if not URL_SAFE_RE.fullmatch(category) or not URL_SAFE_RE.fullmatch(model_name):
                folder_compliant = False
                errors.append(
                    f"Folder path 'models/{category}/{model_name}/' contains non-URL-safe characters."
                )
            model_dir = models_root / category / model_name
            (
                readme_present,
                readme_compliant,
                author_status,
                license_status,
                r_errors,
                r_warnings,
            ) = _check_model_readme(model_dir / "README.md")
            errors.extend(r_errors)
            warnings.extend(r_warnings)

        if file_path.suffix.lower() == ".stl":
            has_3mf_packaging = _has_sibling_3mf(file_path)
            if not has_3mf_packaging:
                errors.append(
                    f"Raw STL '{file_path.name}' is missing a Bambu Lab P2S 3MF package "
                    f"(expected '{file_path.stem}_P2S_ABS.3mf')."
                )

    return ComplianceResult(
        path=Path(path),
        in_models_tree=in_models_tree,
        folder_compliant=folder_compliant,
        filename_url_safe=filename_url_safe,
        readme_present=readme_present,
        readme_compliant=readme_compliant,
        author_status=author_status,
        license_status=license_status,
        size_bytes=size_bytes,
        has_3mf_packaging=has_3mf_packaging,
        passed=len(errors) == 0,
        errors=errors,
        warnings=warnings,
    )


def discover_model_files(targets: Sequence[Path]) -> List[Path]:
    """Collect all supported 3D model files from a list of files or directories."""
    found: List[Path] = []
    seen: set[Path] = set()
    for target in targets:
        p = Path(target)
        if p.is_file():
            if p.suffix.lower() in MODEL_EXTENSIONS:
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    found.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in MODEL_EXTENSIONS:
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        found.append(child)
    return found


def check_repo_compliance(
    targets: Sequence[Path],
    repo_root: Optional[Path] = None,
) -> RepoComplianceSummary:
    """Run compliance checks across all discovered model files."""
    files = discover_model_files(targets)
    results = [check_compliance(f, repo_root=repo_root) for f in files]
    return RepoComplianceSummary(
        total_models=len(results),
        folder_compliant_count=sum(1 for r in results if r.folder_compliant),
        passed_count=sum(1 for r in results if r.passed),
        results=results,
    )
