"""Vorlage für ein modellspezifisches Python-/CAD-Optimierungsskript (`optimize.py`).

Lege eine Kopie dieser Datei als `optimize.py` (oder `<modellname>_optimize.py`)
direkt neben deiner Modelldatei unter `models/<kategorie>/<modellname>/` ab.

Sicherheitshinweis (`AGENTS.md`):
    Begleitende Skripte werden von der P2S-Pipeline niemals automatisch ausgeführt.
    Die Ausführung erfolgt ausschließlich bei expliziter Freigabe durch den Nutzer:

        python3 scripts/optimize_p2s.py models/<kategorie>/<modellname>/teil.stl --allow-model-hooks
"""

from __future__ import annotations

import trimesh

# Optionale Kurzbeschreibung für den deutschen Optimierungsbericht
HOOK_DESCRIPTION = "Modellspezifische Geometrie-Optimierung (Vorlage)"


def optimize_model(mesh: trimesh.Trimesh, context) -> trimesh.Trimesh:
    """Wird pro Teilkörper aufgerufen und gibt das optimierte `trimesh.Trimesh` zurück.

    Args:
        mesh: Kopie des geladenen 3D-Meshes (Einheit: Millimeter).
        context: `ModelHookContext` mit `input_path`, `material`, `quality`,
            `build_volume_mm` und `metadata`.

    Beispiele für typische Anpassungen:
    - Gezielte 90°-Drehung für optimale Faser-/Schichtorientierung unter Last
    - Materialabhängige Skalierung für Passungen (z. B. +0,3 % bei ABS/ASA)
    - Parametrische CAD-Neugenerierung (z. B. mit CadQuery / build123d)
    """
    # Beispiel: Bei ABS/ASA geringfügige X/Y-Passungskorrektur anwenden
    # if context.material in {"ABS", "ASA"}:
    #     mesh.apply_scale([1.003, 1.003, 1.0])

    return mesh
