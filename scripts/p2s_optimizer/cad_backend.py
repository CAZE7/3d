"""Optionale CAD-Integration (.step/.stp) und sichere per-Modell Python-Hooks.

Beachtet die Sicherheitsregeln aus ``AGENTS.md``:
- Externe/begleitende Python-Skripte (``optimize.py``) werden niemals automatisch
  ohne explizite Freigabe (``allow_model_hooks=True`` / ``--allow-model-hooks``)
  ausgeführt.
- Optionale CAD-Backends (``cadquery`` oder ``build123d``) werden dynamisch erkannt;
  fehlen sie, fällt die Kern-Pipeline sauber ohne Absturz zurück.
"""

from __future__ import annotations

import importlib
import importlib.util
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import trimesh

from .profiles import P2S_BUILD_VOLUME_MM

STEP_EXTENSIONS = {".step", ".stp"}
DEFAULT_HOOK_FILENAMES = ("optimize.py",)


@dataclass(frozen=True)
class CadOptions:
    """Optionen für die programmatische CAD-Optimierung von .step/.stp-Dateien."""

    fillet_radius_mm: float = 0.0
    base_chamfer_mm: float = 0.0
    linear_deflection_mm: float = 0.05
    angular_deflection_deg: float = 10.0


@dataclass
class CadLoadResult:
    mesh: trimesh.Trimesh
    backend_used: str
    cad_actions_de: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ModelHookContext:
    """Kontextobjekt, das an eine per-Modell `optimize.py`-Funktion übergeben wird."""

    input_path: Path
    material: str
    quality: str
    build_volume_mm: tuple[float, float, float] = P2S_BUILD_VOLUME_MM
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class ModelHookReport:
    hook_path: Path | None = None
    discovered: bool = False
    executed: bool = False
    skipped_for_security: bool = False
    summary_de: str = ""


class CadBackendUnavailableError(RuntimeError):
    """Wird ausgelöst, wenn eine .step/.stp-Datei ohne installiertes CAD-Backend geladen wird."""


def detect_cad_backend() -> str | None:
    """Erkennt ein verfügbares Python-CAD-Backend (`cadquery` oder `build123d`)."""
    for candidate in ("cadquery", "build123d"):
        if importlib.util.find_spec(candidate) is not None:
            return candidate
    return None


def _load_step_with_cadquery(path: Path, options: CadOptions) -> CadLoadResult:
    import cadquery as cq  # type: ignore[import-not-found]

    actions: list[str] = ["STEP-CAD-Import via CadQuery"]
    shape = cq.importers.importStep(str(path))

    if options.fillet_radius_mm > 0.0:
        try:
            shape = shape.edges().fillet(options.fillet_radius_mm)
            actions.append(
                f"CAD-Verrundung (Fillet R={options.fillet_radius_mm:.2f} mm) zur Spannungsreduktion angewendet"
            )
        except Exception:
            actions.append(
                f"CAD-Verrundung (R={options.fillet_radius_mm:.2f} mm) übersprungen (Kanten nicht verrundbar)"
            )

    if options.base_chamfer_mm > 0.0:
        try:
            shape = shape.faces("<Z").edges().chamfer(options.base_chamfer_mm)
            actions.append(
                f"CAD-Bodenfase (Chamfer {options.base_chamfer_mm:.2f} mm) gegen Elefantenfuß angewendet"
            )
        except Exception:
            actions.append(
                f"CAD-Bodenfase ({options.base_chamfer_mm:.2f} mm) übersprungen (Kanten nicht fasbar)"
            )

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_stl = Path(tmp_dir) / f"{path.stem}.stl"
        cq.exporters.export(
            shape,
            str(tmp_stl),
            tolerance=options.linear_deflection_mm,
            angularTolerance=np.deg2rad(options.angular_deflection_deg),
        )
        mesh = trimesh.load(tmp_stl, force="mesh")
        if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
            raise ValueError(f"CadQuery-Tessellierung lieferte kein gültiges Mesh: {path}")

    actions.append(
        f"Hochauflösende Tessellierung (Abweichung {options.linear_deflection_mm:.3f} mm / "
        f"{options.angular_deflection_deg:.1f}°)"
    )
    return CadLoadResult(mesh=mesh, backend_used="cadquery", cad_actions_de=actions)


def _load_step_with_build123d(path: Path, options: CadOptions) -> CadLoadResult:
    import build123d as b3d  # type: ignore[import-not-found]

    actions: list[str] = ["STEP-CAD-Import via build123d"]
    shape = b3d.import_step(str(path))

    if options.fillet_radius_mm > 0.0:
        try:
            shape = b3d.fillet(shape.edges(), radius=options.fillet_radius_mm)
            actions.append(
                f"CAD-Verrundung (Fillet R={options.fillet_radius_mm:.2f} mm) zur Spannungsreduktion angewendet"
            )
        except Exception:
            actions.append(
                f"CAD-Verrundung (R={options.fillet_radius_mm:.2f} mm) übersprungen (Kanten nicht verrundbar)"
            )

    if options.base_chamfer_mm > 0.0:
        try:
            bottom_face = shape.faces().sort_by(b3d.Axis.Z)[0]
            shape = b3d.chamfer(bottom_face.edges(), length=options.base_chamfer_mm)
            actions.append(
                f"CAD-Bodenfase (Chamfer {options.base_chamfer_mm:.2f} mm) gegen Elefantenfuß angewendet"
            )
        except Exception:
            actions.append(
                f"CAD-Bodenfase ({options.base_chamfer_mm:.2f} mm) übersprungen (Kanten nicht fasbar)"
            )

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_stl = Path(tmp_dir) / f"{path.stem}.stl"
        b3d.export_stl(
            shape,
            str(tmp_stl),
            tolerance=options.linear_deflection_mm,
            angular_tolerance=options.angular_deflection_deg,
        )
        mesh = trimesh.load(tmp_stl, force="mesh")
        if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
            raise ValueError(f"build123d-Tessellierung lieferte kein gültiges Mesh: {path}")

    actions.append(
        f"Hochauflösende Tessellierung (Abweichung {options.linear_deflection_mm:.3f} mm / "
        f"{options.angular_deflection_deg:.1f}°)"
    )
    return CadLoadResult(mesh=mesh, backend_used="build123d", cad_actions_de=actions)


def load_and_optimize_step(
    path: Path,
    options: CadOptions | None = None,
    *,
    backend_override: Callable[[Path, CadOptions], CadLoadResult] | None = None,
) -> CadLoadResult:
    """Lädt eine `.step`/`.stp`-CAD-Datei, optimiert sie optional im CAD und tesselliert sie."""
    if path.suffix.lower() not in STEP_EXTENSIONS:
        raise ValueError(f"Keine STEP-Datei: {path}")

    opts = options or CadOptions()
    if backend_override is not None:
        return backend_override(path, opts)

    backend = detect_cad_backend()
    if backend == "cadquery":
        return _load_step_with_cadquery(path, opts)
    if backend == "build123d":
        return _load_step_with_build123d(path, opts)

    raise CadBackendUnavailableError(
        "Kein Python-CAD-Backend (`cadquery` oder `build123d`) installiert – "
        f"STEP-Datei `{path.name}` kann ohne optionales CAD-Backend nicht tesselliert werden. "
        "Installation: `pip install -r requirements-cad.txt` (oder lokal als `.stl`/`.3mf` exportieren)."
    )


def discover_model_hook(input_path: Path) -> Path | None:
    """Sucht ein optionales per-Modell Python-Optimierungsskript neben der Modelldatei.

    Reihenfolge:
    1. `<modellname>_optimize.py` im selben Verzeichnis
    2. `optimize.py` im selben Verzeichnis
    """
    parent = input_path.parent.resolve()
    candidates = [
        parent / f"{input_path.stem}_optimize.py",
        *[parent / name for name in DEFAULT_HOOK_FILENAMES],
    ]
    for cand in candidates:
        if cand.is_file():
            # Sicherheit: Symlinks dürfen das Modellverzeichnis nicht verlassen
            resolved = cand.resolve()
            try:
                resolved.relative_to(parent)
            except ValueError:
                continue
            return resolved
    return None


def _validate_returned_mesh(mesh: Any, hook_path: Path) -> trimesh.Trimesh:
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError(
            f"Modell-Hook `{hook_path.name}` muss ein nicht-leeres `trimesh.Trimesh` zurückgeben."
        )
    if not np.all(np.isfinite(mesh.vertices)):
        raise ValueError(
            f"Modell-Hook `{hook_path.name}` hat nicht-finite Vertex-Koordinaten zurückgegeben."
        )
    return mesh


def run_model_hook_if_allowed(
    input_path: Path,
    parts: list[tuple[str, trimesh.Trimesh]],
    context: ModelHookContext,
    *,
    allow_model_hooks: bool = False,
) -> tuple[list[tuple[str, trimesh.Trimesh]], ModelHookReport]:
    """Entdeckt ein per-Modell `optimize.py` und führt es nur bei expliziter Freigabe aus."""
    hook_path = discover_model_hook(input_path)
    if hook_path is None:
        return parts, ModelHookReport(discovered=False, executed=False)

    if not allow_model_hooks:
        return parts, ModelHookReport(
            hook_path=hook_path,
            discovered=True,
            executed=False,
            skipped_for_security=True,
            summary_de=(
                f"Modell-Optimierungsskript `{hook_path.name}` erkannt, aber aus Sicherheitsgründen "
                "(`AGENTS.md`) nicht ausgeführt. Explizite Freigabe via `--allow-model-hooks`."
            ),
        )

    spec = importlib.util.spec_from_file_location("p2s_model_hook", hook_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Modell-Hook konnte nicht geladen werden: {hook_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if hasattr(module, "optimize_parts") and callable(module.optimize_parts):
        updated_raw = module.optimize_parts(
            [(name, m.copy()) for name, m in parts],
            context,
        )
        if not isinstance(updated_raw, list) or not updated_raw:
            raise ValueError(
                f"`optimize_parts` in `{hook_path.name}` muss eine nicht-leere Liste von `(name, mesh)` zurückgeben."
            )
        updated_parts = [
            (str(name), _validate_returned_mesh(m, hook_path))
            for name, m in updated_raw
        ]
        note = getattr(module, "HOOK_DESCRIPTION", f"Per-Modell-Hook `{hook_path.name}` (`optimize_parts`) ausgeführt")
        return updated_parts, ModelHookReport(
            hook_path=hook_path,
            discovered=True,
            executed=True,
            summary_de=str(note),
        )

    if hasattr(module, "optimize_model") and callable(module.optimize_model):
        updated_parts = []
        for name, m in parts:
            res_mesh = module.optimize_model(m.copy(), context)
            updated_parts.append((name, _validate_returned_mesh(res_mesh, hook_path)))
        note = getattr(module, "HOOK_DESCRIPTION", f"Per-Modell-Hook `{hook_path.name}` (`optimize_model`) ausgeführt")
        return updated_parts, ModelHookReport(
            hook_path=hook_path,
            discovered=True,
            executed=True,
            summary_de=str(note),
        )

    raise ValueError(
        f"Modell-Hook `{hook_path.name}` definiert weder `optimize_model(mesh, context)` "
        "noch `optimize_parts(parts, context)`."
    )
