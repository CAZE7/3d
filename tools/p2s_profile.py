#!/usr/bin/env python3
"""Declarative Bambu Lab P2S ABS preset validator and 3MF config injector.

Uses only the Python 3 standard library.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
import sys
from typing import Any
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA_PATH = REPO_ROOT / "profiles" / "p2s" / "schema.json"
PROJECT_SETTINGS_MEMBER = "Metadata/project_settings.config"
MODEL_XML_MEMBER = "3D/3dmodel.model"
THREEMF_CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"

_PROFILE_TITLE_RE = re.compile(
    r'(<(?:[\w.-]+:)?metadata\b[^>]*\bname=(["\'])ProfileTitle\2[^>]*)(?:/>|>(.*?)</(?:[\w.-]+:)?metadata>)',
    re.DOTALL,
)
_LAST_METADATA_RE = re.compile(
    r'(</(?:[\w.-]+:)?metadata>|<(?:\w+:)?metadata\b[^>]*/>)',
    re.DOTALL,
)
_MODEL_OPEN_RE = re.compile(r'(<(?:[\w.-]+:)?model\b[^>]*>)', re.DOTALL)


@dataclass
class ValidationIssue:
    key: str
    actual: Any
    expected: str
    message: str


@dataclass
class ValidationReport:
    target: str
    kind: str  # "preset" or "3mf"
    issues: list[ValidationIssue] = field(default_factory=list)
    profile_title_actual: str | None = None
    profile_title_expected: str | None = None

    @property
    def ok(self) -> bool:
        return len(self.issues) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "kind": self.kind,
            "ok": self.ok,
            "issue_count": len(self.issues),
            "profile_title_actual": self.profile_title_actual,
            "profile_title_expected": self.profile_title_expected,
            "issues": [asdict(issue) for issue in self.issues],
        }


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def load_schema(schema_path: Path = DEFAULT_SCHEMA_PATH) -> dict[str, Any]:
    schema = load_json(schema_path)
    if "tracked_keys" not in schema or not isinstance(schema["tracked_keys"], dict):
        raise ValueError(f"Schema {schema_path} is missing 'tracked_keys' mapping")
    return schema


def _format_expected(rule: dict[str, Any]) -> str:
    value_type = rule["value_type"]
    unit = rule.get("unit", "")
    suffix = "%" if value_type == "percent" else (f" {unit}" if unit else "")

    if value_type == "enum":
        allowed = rule.get("allowed", [])
        if len(allowed) == 1:
            return f"== {allowed[0]}"
        return f"in {{{', '.join(str(x) for x in allowed)}}}"

    min_val = rule.get("min")
    max_val = rule.get("max")
    if min_val is not None and max_val is not None:
        if min_val == max_val:
            return f"== {min_val}{suffix}"
        return f"{min_val}{suffix} .. {max_val}{suffix}"
    if min_val is not None:
        return f">= {min_val}{suffix}"
    if max_val is not None:
        return f"<= {max_val}{suffix}"
    return f"target {rule.get('target')}"


def _parse_numeric(raw: str, is_percent: bool) -> float | None:
    text = str(raw).strip()
    if is_percent:
        if not text.endswith("%"):
            return None
        text = text[:-1].strip()
    try:
        return float(text)
    except ValueError:
        return None


def _extract_primary_value(value: Any, container: str) -> tuple[Any, str | None]:
    if container == "list":
        if isinstance(value, list):
            if not value:
                return None, "Expected non-empty list"
            return value[0], None
        return None, f"Expected list, got {type(value).__name__}"
    if container == "scalar":
        if isinstance(value, list):
            return None, "Expected scalar string, got list"
        return value, None
    return value, None


def validate_setting_value(
    key: str,
    raw_value: Any,
    rule: dict[str, Any],
    strict_container: bool = False,
) -> ValidationIssue | None:
    expected_str = _format_expected(rule)
    container = rule.get("container", "scalar")

    if strict_container:
        primary, container_err = _extract_primary_value(raw_value, container)
        if container_err is not None:
            return ValidationIssue(
                key=key,
                actual=raw_value,
                expected=f"{container} ({expected_str})",
                message=f"{key}: {container_err}",
            )
    else:
        if isinstance(raw_value, list):
            if not raw_value:
                return ValidationIssue(
                    key=key,
                    actual=raw_value,
                    expected=expected_str,
                    message=f"{key}: empty list (expected {expected_str})",
                )
            primary = raw_value[0]
        else:
            primary = raw_value

    value_type = rule["value_type"]
    if value_type == "enum":
        allowed = [str(item) for item in rule.get("allowed", [])]
        if str(primary) not in allowed:
            return ValidationIssue(
                key=key,
                actual=raw_value,
                expected=expected_str,
                message=f"{key}: got {primary!r}, expected {expected_str}",
            )
        return None

    is_percent = value_type == "percent"
    parsed = _parse_numeric(str(primary), is_percent=is_percent)
    if parsed is None:
        return ValidationIssue(
            key=key,
            actual=raw_value,
            expected=expected_str,
            message=f"{key}: unparseable value {primary!r}, expected {expected_str}",
        )

    min_val = rule.get("min")
    max_val = rule.get("max")
    if min_val is not None and parsed < float(min_val):
        return ValidationIssue(
            key=key,
            actual=raw_value,
            expected=expected_str,
            message=f"{key}: {primary} is below minimum (expected {expected_str})",
        )
    if max_val is not None and parsed > float(max_val):
        return ValidationIssue(
            key=key,
            actual=raw_value,
            expected=expected_str,
            message=f"{key}: {primary} exceeds maximum (expected {expected_str})",
        )
    return None


def _normalize_layer_height(raw: Any) -> str:
    text = str(raw[0] if isinstance(raw, list) and raw else raw).strip()
    try:
        val = float(text)
        formatted = f"{val:.4f}".rstrip("0").rstrip(".")
        return formatted if formatted else "0"
    except ValueError:
        return text


def _normalize_wall_loops(raw: Any) -> str:
    text = str(raw[0] if isinstance(raw, list) and raw else raw).strip()
    try:
        val = int(float(text))
        return str(val)
    except ValueError:
        return text


def _normalize_infill(raw: Any) -> str:
    text = str(raw[0] if isinstance(raw, list) and raw else raw).strip()
    if text and not text.endswith("%"):
        text = f"{text}%"
    return text


def format_profile_title(config: dict[str, Any]) -> str | None:
    if (
        "layer_height" not in config
        or "wall_loops" not in config
        or "sparse_infill_density" not in config
    ):
        return None
    lh = _normalize_layer_height(config["layer_height"])
    walls = _normalize_wall_loops(config["wall_loops"])
    infill = _normalize_infill(config["sparse_infill_density"])
    wall_label = "wall" if walls == "1" else "walls"
    return f"{lh}mm layer, {walls} {wall_label}, {infill} infill"


def extract_profile_title(xml_bytes: bytes) -> str | None:
    root = ET.fromstring(xml_bytes)
    for elem in root.iter():
        tag = elem.tag
        if tag == f"{{{THREEMF_CORE_NS}}}metadata" or tag == "metadata" or tag.endswith("}metadata"):
            if elem.attrib.get("name") == "ProfileTitle":
                return (elem.text or "").strip()
    return None


def update_model_profile_title(xml_bytes: bytes, new_title: str) -> bytes:
    """Update or insert <metadata name="ProfileTitle"> while preserving XML namespaces and structure."""
    # Validate input XML first.
    ET.fromstring(xml_bytes)
    xml_text = xml_bytes.decode("utf-8")
    escaped_title = xml_escape(new_title)

    if _PROFILE_TITLE_RE.search(xml_text):
        updated_text = _PROFILE_TITLE_RE.sub(
            lambda m: f"{m.group(1)}>{escaped_title}</metadata>",
            xml_text,
            count=1,
        )
    else:
        matches = list(_LAST_METADATA_RE.finditer(xml_text))
        snippet = f'\n <metadata name="ProfileTitle">{escaped_title}</metadata>'
        if matches:
            insert_at = matches[-1].end()
            updated_text = xml_text[:insert_at] + snippet + xml_text[insert_at:]
        else:
            open_match = _MODEL_OPEN_RE.search(xml_text)
            if not open_match:
                raise ValueError("3D/3dmodel.model is missing <model> root element")
            insert_at = open_match.end()
            updated_text = xml_text[:insert_at] + snippet + xml_text[insert_at:]

    updated_bytes = updated_text.encode("utf-8")
    # Verify output XML is well-formed and contains the updated title.
    parsed_title = extract_profile_title(updated_bytes)
    if parsed_title != new_title:
        raise ValueError(
            f"Failed to verify updated ProfileTitle (expected {new_title!r}, got {parsed_title!r})"
        )
    return updated_bytes


def validate_preset(preset_path: Path, schema: dict[str, Any]) -> ValidationReport:
    report = ValidationReport(target=str(preset_path), kind="preset")
    try:
        preset = load_json(preset_path)
    except Exception as exc:
        report.issues.append(
            ValidationIssue(
                key="<file>",
                actual=str(preset_path),
                expected="valid JSON object",
                message=f"Failed to read preset JSON: {exc}",
            )
        )
        return report

    for req_field in schema.get("required_preset_fields", []):
        if req_field not in preset or preset[req_field] in (None, "", {}):
            report.issues.append(
                ValidationIssue(
                    key=req_field,
                    actual=preset.get(req_field),
                    expected="non-empty required field",
                    message=f"Missing or empty required preset field: {req_field}",
                )
            )

    settings = preset.get("settings")
    if not isinstance(settings, dict):
        report.issues.append(
            ValidationIssue(
                key="settings",
                actual=type(settings).__name__,
                expected="JSON object",
                message="Preset 'settings' must be a JSON object",
            )
        )
        return report

    tracked_keys = schema["tracked_keys"]
    for key, rule in tracked_keys.items():
        if key not in settings:
            report.issues.append(
                ValidationIssue(
                    key=key,
                    actual=None,
                    expected=_format_expected(rule),
                    message=f"{key}: missing from preset settings (expected {_format_expected(rule)})",
                )
            )
            continue
        issue = validate_setting_value(key, settings[key], rule, strict_container=True)
        if issue is not None:
            report.issues.append(issue)

    return report


def validate_3mf(archive_path: Path, schema: dict[str, Any]) -> ValidationReport:
    report = ValidationReport(target=str(archive_path), kind="3mf")
    if not archive_path.is_file():
        report.issues.append(
            ValidationIssue(
                key="<file>",
                actual=str(archive_path),
                expected="existing .3mf file",
                message=f"File not found: {archive_path}",
            )
        )
        return report

    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            names = set(zf.namelist())
            if PROJECT_SETTINGS_MEMBER not in names:
                report.issues.append(
                    ValidationIssue(
                        key=PROJECT_SETTINGS_MEMBER,
                        actual=None,
                        expected="present in 3MF archive",
                        message=f"Missing required archive entry: {PROJECT_SETTINGS_MEMBER}",
                    )
                )
                return report
            if MODEL_XML_MEMBER not in names:
                report.issues.append(
                    ValidationIssue(
                        key=MODEL_XML_MEMBER,
                        actual=None,
                        expected="present in 3MF archive",
                        message=f"Missing required archive entry: {MODEL_XML_MEMBER}",
                    )
                )
                return report

            config = json.loads(zf.read(PROJECT_SETTINGS_MEMBER).decode("utf-8"))
            model_xml = zf.read(MODEL_XML_MEMBER)
    except Exception as exc:
        report.issues.append(
            ValidationIssue(
                key="<archive>",
                actual=str(archive_path),
                expected="valid .3mf ZIP archive",
                message=f"Failed to read 3MF archive: {exc}",
            )
        )
        return report

    for key, rule in schema["tracked_keys"].items():
        if key not in config:
            report.issues.append(
                ValidationIssue(
                    key=key,
                    actual=None,
                    expected=_format_expected(rule),
                    message=f"{key}: missing from {PROJECT_SETTINGS_MEMBER} (expected {_format_expected(rule)})",
                )
            )
            continue
        issue = validate_setting_value(key, config[key], rule, strict_container=False)
        if issue is not None:
            report.issues.append(issue)

    try:
        actual_title = extract_profile_title(model_xml)
    except ET.ParseError as exc:
        report.issues.append(
            ValidationIssue(
                key=MODEL_XML_MEMBER,
                actual="<invalid XML>",
                expected="well-formed XML",
                message=f"Failed to parse {MODEL_XML_MEMBER}: {exc}",
            )
        )
        return report

    expected_title = format_profile_title(config)
    report.profile_title_actual = actual_title
    report.profile_title_expected = expected_title

    if expected_title is not None and actual_title != expected_title:
        report.issues.append(
            ValidationIssue(
                key="ProfileTitle",
                actual=actual_title,
                expected=expected_title,
                message=(
                    f"ProfileTitle: got {actual_title!r}, expected {expected_title!r}"
                ),
            )
        )

    return report


def merge_settings(
    existing_config: dict[str, Any],
    preset_settings: dict[str, Any],
) -> dict[str, Any]:
    """Merge preset settings into an existing project_settings.config dictionary.

    When an existing key holds a multi-element list (e.g. per-extruder variants in
    Bambu Studio) and the preset supplies a single-element list, the preset value
    is broadcast across all slots to preserve list length and keep every slot valid.
    """
    merged = dict(existing_config)
    for key, preset_val in preset_settings.items():
        existing_val = existing_config.get(key)
        if (
            isinstance(preset_val, list)
            and len(preset_val) == 1
            and isinstance(existing_val, list)
            and len(existing_val) > 1
        ):
            merged[key] = [preset_val[0]] * len(existing_val)
        elif isinstance(preset_val, list):
            merged[key] = list(preset_val)
        else:
            merged[key] = preset_val
    return merged


def inject_preset(
    input_path: Path,
    preset_path: Path,
    output_path: Path,
    schema: dict[str, Any],
    force: bool = False,
) -> tuple[ValidationReport, dict[str, Any]]:
    if not input_path.is_file():
        raise FileNotFoundError(f"Input .3mf file not found: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError(
            "Output path must be distinct from input path to preserve original model files."
        )
    if output_path.exists() and not force:
        raise FileExistsError(
            f"Output file already exists: {output_path}. Pass --force to overwrite."
        )

    preset_report = validate_preset(preset_path, schema)
    if not preset_report.ok:
        details = "; ".join(issue.message for issue in preset_report.issues)
        raise ValueError(f"Preset validation failed for {preset_path}: {details}")

    preset = load_json(preset_path)
    preset_settings = preset["settings"]

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(input_path, "r") as src_zip:
        names = set(src_zip.namelist())
        if PROJECT_SETTINGS_MEMBER not in names:
            raise ValueError(f"Input archive is missing {PROJECT_SETTINGS_MEMBER}")
        if MODEL_XML_MEMBER not in names:
            raise ValueError(f"Input archive is missing {MODEL_XML_MEMBER}")

        existing_config = json.loads(src_zip.read(PROJECT_SETTINGS_MEMBER).decode("utf-8"))
        merged_config = merge_settings(existing_config, preset_settings)
        new_profile_title = format_profile_title(merged_config)
        if new_profile_title is None:
            raise ValueError(
                "Merged configuration is missing layer_height, wall_loops, or sparse_infill_density"
            )

        updated_model_xml = update_model_profile_title(
            src_zip.read(MODEL_XML_MEMBER),
            new_profile_title,
        )
        updated_config_bytes = (
            json.dumps(merged_config, indent=4, ensure_ascii=False) + "\n"
        ).encode("utf-8")

        with zipfile.ZipFile(output_path, "w") as dst_zip:
            for item in src_zip.infolist():
                new_info = zipfile.ZipInfo(
                    filename=item.filename,
                    date_time=item.date_time,
                )
                new_info.compress_type = item.compress_type
                new_info.external_attr = item.external_attr
                new_info.comment = item.comment
                new_info.extra = item.extra

                if item.filename == PROJECT_SETTINGS_MEMBER:
                    dst_zip.writestr(new_info, updated_config_bytes)
                elif item.filename == MODEL_XML_MEMBER:
                    dst_zip.writestr(new_info, updated_model_xml)
                else:
                    dst_zip.writestr(new_info, src_zip.read(item.filename))

    validation_report = validate_3mf(output_path, schema)
    summary = {
        "input": str(input_path),
        "output": str(output_path),
        "preset": str(preset_path),
        "preset_id": preset.get("id"),
        "injected_keys": len(preset_settings),
        "profile_title": new_profile_title,
        "validation_ok": validation_report.ok,
    }
    return validation_report, summary


def _expand_preset_paths(paths: list[str], schema_path: Path) -> list[Path]:
    resolved_schema = schema_path.resolve()
    result: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for child in sorted(p.glob("*.json")):
                if child.resolve() != resolved_schema:
                    result.append(child)
        else:
            result.append(p)
    return result


def _expand_3mf_paths(paths: list[str]) -> list[Path]:
    result: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            result.extend(sorted(p.rglob("*.3mf")))
        else:
            result.append(p)
    return result


def _print_reports(reports: list[ValidationReport], as_json: bool) -> None:
    if as_json:
        print(json.dumps([r.to_dict() for r in reports], indent=2, ensure_ascii=False))
        return

    for report in reports:
        status = "PASS" if report.ok else "FAIL"
        print(f"[{status}] {report.target}")
        if report.ok:
            if report.kind == "3mf" and report.profile_title_actual:
                print(f"  ProfileTitle: {report.profile_title_actual}")
        else:
            for issue in report.issues:
                print(f"  - {issue.message}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="p2s_profile.py",
        description="Validate declarative Bambu Lab P2S ABS presets and 3MF archives, or inject presets into new 3MF variants.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_preset = subparsers.add_parser(
        "validate-preset",
        help="Validate one or more declarative P2S JSON preset files (or directories) against schema.json.",
    )
    p_preset.add_argument(
        "paths",
        nargs="+",
        help="Preset JSON file(s) or directory containing presets.",
    )
    p_preset.add_argument(
        "--schema",
        default=str(DEFAULT_SCHEMA_PATH),
        help=f"Path to validation schema JSON (default: {DEFAULT_SCHEMA_PATH}).",
    )
    p_preset.add_argument(
        "--json",
        action="store_true",
        help="Emit validation report as JSON.",
    )

    p_validate = subparsers.add_parser(
        "validate",
        help="Validate Metadata/project_settings.config and 3D/3dmodel.model inside .3mf archive(s).",
    )
    p_validate.add_argument(
        "paths",
        nargs="+",
        help=".3mf file(s) or directory to search recursively for .3mf files.",
    )
    p_validate.add_argument(
        "--schema",
        default=str(DEFAULT_SCHEMA_PATH),
        help=f"Path to validation schema JSON (default: {DEFAULT_SCHEMA_PATH}).",
    )
    p_validate.add_argument(
        "--json",
        action="store_true",
        help="Emit validation report as JSON.",
    )

    p_inject = subparsers.add_parser(
        "inject",
        help="Copy an input .3mf to a new output file, merge preset keys, and synchronize ProfileTitle.",
    )
    p_inject.add_argument("input", help="Path to source .3mf file (never modified).")
    p_inject.add_argument(
        "--preset",
        required=True,
        help="Path to declarative P2S preset JSON file.",
    )
    p_inject.add_argument(
        "--output",
        required=True,
        help="Path to write the new .3mf file (must differ from input).",
    )
    p_inject.add_argument(
        "--force",
        action="store_true",
        help="Allow overwriting an existing output file (input file is still protected).",
    )
    p_inject.add_argument(
        "--schema",
        default=str(DEFAULT_SCHEMA_PATH),
        help=f"Path to validation schema JSON (default: {DEFAULT_SCHEMA_PATH}).",
    )
    p_inject.add_argument(
        "--json",
        action="store_true",
        help="Emit injection and validation summary as JSON.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    schema_path = Path(args.schema)

    try:
        schema = load_schema(schema_path)
    except Exception as exc:
        print(f"Error loading schema {schema_path}: {exc}", file=sys.stderr)
        return 2

    if args.command == "validate-preset":
        targets = _expand_preset_paths(args.paths, schema_path)
        if not targets:
            print("No preset JSON files found.", file=sys.stderr)
            return 2
        reports = [validate_preset(p, schema) for p in targets]
        _print_reports(reports, as_json=args.json)
        return 0 if all(r.ok for r in reports) else 1

    if args.command == "validate":
        targets = _expand_3mf_paths(args.paths)
        if not targets:
            print("No .3mf files found.", file=sys.stderr)
            return 2
        reports = [validate_3mf(p, schema) for p in targets]
        _print_reports(reports, as_json=args.json)
        return 0 if all(r.ok for r in reports) else 1

    if args.command == "inject":
        try:
            report, summary = inject_preset(
                input_path=Path(args.input),
                preset_path=Path(args.preset),
                output_path=Path(args.output),
                schema=schema,
                force=args.force,
            )
        except Exception as exc:
            print(f"Injection failed: {exc}", file=sys.stderr)
            return 2

        if args.json:
            print(
                json.dumps(
                    {"summary": summary, "validation": report.to_dict()},
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            status = "PASS" if report.ok else "FAIL"
            print(f"[{status}] Injected {summary['preset_id']} -> {summary['output']}")
            print(f"  Injected keys: {summary['injected_keys']}")
            print(f"  ProfileTitle:  {summary['profile_title']}")
            if not report.ok:
                for issue in report.issues:
                    print(f"  - {issue.message}")
        return 0 if report.ok else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
