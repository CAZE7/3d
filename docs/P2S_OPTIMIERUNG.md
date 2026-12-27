# Automatisierte 3D-Druck-Optimierung für den Bambu Lab P2S

Dieses Repository enthält eine **zweistufige, automatisierte Optimierungspipeline** für den **Bambu Lab P2S** (0,4 mm Düse, Bauraum 256 × 256 × 256 mm, Textured PEI Plate):

1. **Stufe 1 – CAD- & Python-Struktur-/Geometrie-Optimierung (DfAM):** Optimiert `.stl`-, `.3mf`- und `.step`/`.stp`-Dateien vom geometrischen und strukturellen Aufbau her (intelligente Druckorientierung, Mesh-Reparatur, Basis-Planarisierung, optionales Taubin-Smoothing, Schrumpfungs-/Bohrungskompensation, Kerbspannungs- & Warping-Diagnose, optionale CAD-Fillets/Fasen sowie opt-in per-Modell Python-Hooks).
2. **Stufe 2 – Bambu Lab P2S Slicer- & 3MF-Packaging:** Verpackt die optimierten Bauteile mit referenzgeprüften P2S-Druckeinstellungen sowie adaptiven Strukturverstärkungen in eine Bambu-Studio-/OrcaSlicer-kompatible `.3mf`-Projektdatei und validiert das Ergebnis vollständig.

## Sicherheits- und Repository-Regeln

- **Originaldateien bleiben unberührt:** Quelldateien werden niemals überschrieben oder gelöscht. Jede optimierte Variante erhält einen eigenen Dateinamen nach dem Schema `<dateiname>_P2S_<MATERIAL>_optimiert.3mf` (bei `standard`-Qualität `<dateiname>_P2S_<MATERIAL>_standard_optimiert.3mf`).
- **Schleifenschutz:** Dateien mit `*_optimiert*.3mf` werden bei Verzeichnisscans und GitHub-Actions-Triggern automatisch übersprungen.
- **Sichere Hook-Ausführung (`AGENTS.md`):** Begleitende Python-Skripte (`optimize.py`) in Modellordnern werden **niemals** automatisch ausgeführt (auch nicht bei `push` oder `pull_request`). Sie laufen ausschließlich bei expliziter Freigabe (`--allow-model-hooks` lokal oder manuelles `workflow_dispatch`-Opt-In für eigene geprüfte Modelle).
- **Keine erfundenen Metadaten:** Vorhandene 3MF-Metadaten (z. B. `Title`, `Designer`, `License`) werden übernommen; fehlende Angaben werden im Bericht ausdrücklich als `nicht angegeben` ausgewiesen.
- **Keine direkten Pushes auf `main`:** Automatische Läufe öffnen einen Pull Request (`automation/p2s-optimize`) zur Prüfung.

---

## Automatischer Ablauf (GitHub Actions)

Workflow-Datei: [`.github/workflows/optimize-3d-p2s.yml`](../.github/workflows/optimize-3d-p2s.yml)

### 1. Automatische Auslöser (`push` & `pull_request`)
Sobald neue oder geänderte `.stl`-, `.3mf`- oder `.step`/`.stp`-Dateien unter `models/**` hinzugefügt werden (ausgenommen `*_optimiert*.3mf`):
1. Ermittelt der Workflow ausschließlich die neu hinzugefügten bzw. geänderten unoptimierten Modelldateien.
2. Führt `scripts/optimize_p2s.py` mit dem Standardprofil (`ABS`, `industrial`) inklusive DfAM-Strukturdiagnose und adaptiver 3MF-Strukturverstärkung aus.
3. Validiert jede erzeugte `.3mf`-Datei (`--validate-only`: ZIP-Integrität, XML-Struktur, gültige Geometrie, P2S-Druckerprofil).
4. Veröffentlicht den deutschen Optimierungsbericht (Stufe 1 DfAM + Stufe 2 P2S-3MF) in der **Workflow-Zusammenfassung** (`GITHUB_STEP_SUMMARY`) und lädt die optimierten `.3mf`-Dateien sowie Markdown-/JSON-Berichte als **Workflow-Artefakt** hoch.
5. Erstellt bei einem `push` auf `main` automatisch einen **Pull Request** mit den neuen `*_optimiert.3mf`-Varianten.

### 2. Manueller Start (`workflow_dispatch`)
Unter **Actions → „Bambu Lab P2S 3D-Druck-Optimierung“ → Run workflow** können folgende Parameter frei gewählt werden:

| Eingabe | Standard | Beschreibung |
|---|---|---|
| `target_path` | `models` | Einzelne Datei oder Ordner (rekursiv) |
| `material` | `ABS` | Material-Preset (`ABS`, `ASA`, `PETG`, `PLA`) |
| `quality` | `industrial` | Qualitätsprofil (`industrial` = 0,12 mm, `standard` = 0,20 mm) |
| `supports` | `auto` | Stützstrukturen (`auto` bei > 1 % Überhang, `on`, `off`) |
| `auto_orient` | `false` | Intelligente DfAM-Druckorientierung (planare Basisflächen, konvexe Hülle, Überhänge) |
| `smooth_mesh` | `false` | Volumen-erhaltendes Taubin-Smoothing mit Maßhaltigkeitsprüfung |
| `shrinkage_xy` | `0` | Optionale geometrische XY-Schrumpfungskompensation in % (z. B. `0.5`) |
| `hole_compensation` | `0` | Optionale Bohrungskompensation (`xy_hole_compensation`) in mm (z. B. `0.1`) |
| `structural_reinforcement` | `true` | Automatische 3MF-Strukturverstärkungen (Wandlinien, Gyroid-Infill, Brim) |
| `allow_model_hooks` | `false` | Modellspezifische `optimize.py`-Hooks ausführen *(nur für geprüfte eigene Modelle aktivieren!)* |
| `force` | `false` | Bestehende `*_optimiert.3mf`-Varianten neu erzeugen |
| `create_pr` | `true` | Pull Request mit den Ergebnissen erstellen |

---

## Lokale Nutzung (CLI)

### Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Optional: CAD-Backend für direkten .step/.stp-Import und BREP-Fillets/-Fasen
pip install -r requirements-cad.txt
```

### Beispiele

```bash
# Einzelne STL-Datei mit Industriequalität (ABS) + intelligenter DfAM-Ausrichtung optimieren
python3 scripts/optimize_p2s.py models/light-large-vs30.stl --auto-orient

# Gesamten Ordner models/ scannen (bereits optimierte Dateien werden übersprungen)
python3 scripts/optimize_p2s.py models/ --report optimization-report.md

# Strukturoptimierung mit Schrumpfungs- & Bohrungskompensation + Taubin-Smoothing
python3 scripts/optimize_p2s.py models/mein-teil.stl \
  --material ABS \
  --quality industrial \
  --auto-orient \
  --smooth-mesh \
  --shrinkage-xy 0.5 \
  --hole-compensation 0.1 \
  --report bericht.md

# STEP-CAD-Datei mit automatischer Verrundung & Bodenfase (erfordert cadquery oder build123d)
python3 scripts/optimize_p2s.py models/halterung/halterung.step \
  --cad-fillet 1.0 \
  --cad-chamfer 0.4 \
  --auto-orient

# Modell mit eigenem geprüftem optimize.py-Hook ausführen (explizites Opt-In)
python3 scripts/optimize_p2s.py models/halterung/halterung.stl --allow-model-hooks

# Nur analysieren (Dry-Run ohne .3mf zu schreiben)
python3 scripts/optimize_p2s.py models/light-large-vs30.stl --dry-run

# Bestehende .3mf-Datei validieren
python3 scripts/optimize_p2s.py --validate-only models/Sprinter_907_Staufach_P2S_ABS_optimiert.3mf
```

---

## Stufe 1: CAD- & Python-Struktur-/Geometrie-Optimierung (DfAM)

1. **Intelligente Druckorientierung (`--auto-orient`):**
   - Bewertet automatisch Kandidaten aus **planaren Basisflächen** (koplanare Flächencluster), **stabilen Posen der konvexen Hülle** und **Kardinalachsen** (`±X, ±Y, ±Z`).
   - Optimiert auf maximale Druckbett-Auflagefläche, minimale ungestützte Überhänge (> 45° und steile Überhänge > 60°), geringe Z-Bauhöhe und minimiertes Warping-Risiko.
2. **Mesh-Bereinigung, Reparatur & geometrische Optimierung:**
   - Verschmelzen doppelter Vertices, Entfernen doppelter/degenerierter Dreiecke, automatisches Schließen offener Löcher (`fill_holes`) und Normalen-/Winding-Korrektur (`fix_normals`).
   - **Sichere Basis-Planarisierung:** Richtet minimal unebene Basis-Vertices (≤ 0,08 mm über `min_z`) sauber auf `Z = 0,00 mm` aus und verwirft die Änderung automatisch, falls die Wasserdichtigkeit beeinträchtigt würde.
   - **Volumen-erhaltendes Taubin-Smoothing (`--smooth-mesh`):** Glättet grobe Tessellierungsstufen mit Maßhaltigkeits- und Volumenprüfung (< 1,5 % Volumenabweichung).
   - **Schrumpfungs- & Passungskompensation:** Optionale geometrische XY/Z-Skalierung (`--shrinkage-xy`, `--shrinkage-z`) sowie Bambu-Studio-Bohrungskompensation (`--hole-compensation` → `xy_hole_compensation`).
   - Zentrierung auf dem P2S-Druckbett (`X = 128 mm`, `Y = 128 mm`) und Erdung auf `Z = 0,00 mm`.
3. **Strukturelle DfAM-Diagnose & adaptive 3MF-Verstärkungen:**
   - **Bauraumprüfung:** Passung innerhalb 256 × 256 × 256 mm (inkl. Brim-Zuschlag).
   - **Überhang-Analyse:** Flächenanteil überhängender Flächen (> 45° und steil > 60°) mit automatischer Support-Empfehlung.
   - **Dünnwand-Diagnose:** Stichprobenbasierte Wandstärkenschätzung gegen 0,80 mm (2 × 0,40 mm Außenwandbreite bei 0,4 mm Düse).
   - **Kerbspannungs-Analyse:** Erkennt scharfe konkave Innenübergänge (> 75° ohne Verrundung), empfiehlt CAD-Fillets (R ≥ 1,5 mm) und verstärkt die 3MF automatisch (5 Wandlinien + isotropes `gyroid`-Infill).
   - **Warping-Risiko-Analyse:** Bewertet Grundfläche, Spannweite, Seitenverhältnis und Material (ABS/ASA vs. PETG/PLA) und erhöht bei hohem Risiko automatisch den äußeren Brim auf 10 mm.
4. **CAD-Integration (`.step`/`.stp`) & per-Modell Python-Hooks (`optimize.py`):**
   - **`.step`/`.stp`-Dateien:** Werden über ein optionales Python-CAD-Backend (`cadquery` oder `build123d` via `requirements-cad.txt`) importiert, optional mit Verrundungen (`--cad-fillet`) und Bodenfase (`--cad-chamfer`) versehen, hochauflösend tesselliert und direkt in die P2S-Pipeline übergeben. Ohne installiertes CAD-Backend erfolgt ein sauberer Hinweis-Fallback ohne Abbruch der Kernpipeline.
   - **Modellspezifische Python-Hooks (`optimize.py`):** Liegt neben einer Modelldatei eine `optimize.py` (oder `<modellname>_optimize.py`), erkennt die Pipeline diese automatisch. Gemäß `AGENTS.md` wird sie standardmäßig **nicht** ausgeführt, sondern nur bei explizitem `--allow-model-hooks`. Eine kommentierte Vorlage liegt in [`scripts/p2s_optimizer/templates/model_optimize_template.py`](../scripts/p2s_optimizer/templates/model_optimize_template.py).

---

## Stufe 2: Bambu Lab P2S Druckprofile & Herkunft (3MF)

### Qualitätsprofile

| Parameter | `industrial` *(Standard)* | `standard` |
|---|---|---|
| Herkunft | Referenzgeprüft aus `Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf` | Referenzgeprüft aus `Sprinter_907_Staufach_P2S_ABS_optimiert.3mf` |
| Schichthöhe / 1. Schicht | `0,12 mm` / `0,20 mm` | `0,20 mm` / `0,20 mm` |
| Wandlinien / Generator | `4` / `arachne` (`precise_outer_wall = 1`) | `3` / `arachne` (`precise_outer_wall = 1`) |
| Linienbreite Außen / Oberfläche | `0,40 mm` / `0,38 mm` | `0,42 mm` / `0,42 mm` |
| Decke / Boden | `9` / `7` Schichten (`1,1 mm` Decke) | `5` / `4` Schichten (`1,0 mm` Decke) |
| Infill | `30 %` `crosshatch` | `15 %` `crosshatch` |
| Naht / Scarf-Seam | `aligned` / `contour` | `aligned` / `none` |
| Geschwindigkeit Außen / Oberfläche | `75 mm/s` / `60 mm/s` | `110 mm/s` / `100 mm/s` |
| Beschleunigung Standard / Außenwand | `6000 mm/s²` / `2500 mm/s²` | `10000 mm/s²` / `4000 mm/s²` |
| Arc Fitting / Auflösung | Aktiv (`1`) / `0,008 mm` | Aus (`0`) / `0,012 mm` |
| Stützstrukturen | `normal(auto)`, Stil `snug`, nur Druckbett, 25° | `normal(auto)`, Stil `snug`, nur Druckbett, 25° |

### Material-Presets

| Material | Düse (1. Schicht) | Druckbett (Textured PEI) | Kühlung (Min / Max / Überhang) | Schrumpfung | Status / Herkunft |
|---|---|---|---|---|---|
| `ABS` *(Standard)* | 270 °C (260 °C) | 100 °C | 0 % / 20 % / 35 % (erste 4 Schichten aus) | 99,5 % | **Referenzgeprüft** (`PERFEKT.3mf`) |
| `ASA` | 265 °C (260 °C) | 100 °C | 0 % / 20 % / 35 % (erste 4 Schichten aus) | 99,5 % | Abgeleitet vom P2S-ABS-Referenzprofil |
| `PETG` | 255 °C (250 °C) | 70 °C | 10 % / 40 % / 60 % (erste 3 Schichten aus) | 100 % | Abgeleitet für P2S (im Slicer prüfen) |
| `PLA` | 220 °C (220 °C) | 55 °C | 60 % / 100 % / 100 % (Aux-Lüfter 70 %) | 100 % | Abgeleitet für P2S (im Slicer prüfen) |

### Eigene Presets anpassen
Alle Drucker-, Qualitäts- und Materialdefinitionen liegen zentral in [`scripts/p2s_optimizer/profiles.py`](../scripts/p2s_optimizer/profiles.py). Das vollständige Bambu-Studio-Basisprofil befindet sich in `scripts/p2s_optimizer/templates/p2s_base_project_settings.json`. Nach Anpassungen können die Tests mit `pytest -v` ausgeführt werden.
