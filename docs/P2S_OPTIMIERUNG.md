# Automatisierte 3D-Druck-Optimierung für den Bambu Lab P2S

Dieses Repository enthält eine automatisierte Optimierungspipeline, die `.stl`- und `.3mf`-Dateien auf **Industriequalität für den Bambu Lab P2S** (0,4 mm Düse, Bauraum 256 × 256 × 256 mm, Textured PEI Plate) prüft, repariert und als Bambu-Studio-/OrcaSlicer-kompatible `.3mf`-Projektdatei verpackt.

## Sicherheits- und Repository-Regeln

- **Originaldateien bleiben unberührt:** Quelldateien werden niemals überschrieben oder gelöscht. Jede optimierte Variante erhält einen eigenen Dateinamen nach dem Schema `<dateiname>_P2S_<MATERIAL>_optimiert.3mf` (bei `standard`-Qualität `<dateiname>_P2S_<MATERIAL>_standard_optimiert.3mf`).
- **Schleifenschutz:** Dateien mit `*_optimiert*.3mf` werden bei Verzeichnisscans und GitHub-Actions-Triggern automatisch übersprungen.
- **Keine erfundenen Metadaten:** Vorhandene 3MF-Metadaten (z. B. `Title`, `Designer`, `License`) werden übernommen; fehlende Angaben werden im Bericht ausdrücklich als `nicht angegeben` ausgewiesen.
- **Keine direkten Pushes auf `main`:** Automatische Läufe öffnen einen Pull Request (`automation/p2s-optimize`) zur Prüfung.

---

## Automatischer Ablauf (GitHub Actions)

Workflow-Datei: [`.github/workflows/optimize-3d-p2s.yml`](../.github/workflows/optimize-3d-p2s.yml)

### 1. Automatische Auslöser (`push` & `pull_request`)
Sobald neue oder geänderte `.stl`- oder `.3mf`-Dateien unter `models/**` hinzugefügt werden (ausgenommen `*_optimiert*.3mf`):
1. Ermittelt der Workflow ausschließlich die neu hinzugefügten bzw. geänderten unoptimierten Modelldateien.
2. Führt `scripts/optimize_p2s.py` mit dem Standardprofil (`ABS`, `industrial`) aus.
3. Validiert jede erzeugte `.3mf`-Datei (`--validate-only`: ZIP-Integrität, XML-Struktur, gültige Geometrie, P2S-Druckerprofil).
4. Veröffentlicht den deutschen Optimierungsbericht in der **Workflow-Zusammenfassung** (`GITHUB_STEP_SUMMARY`) und lädt die optimierten `.3mf`-Dateien sowie Markdown-/JSON-Berichte als **Workflow-Artefakt** hoch.
5. Erstellt bei einem `push` auf `main` automatisch einen **Pull Request** mit den neuen `*_optimiert.3mf`-Varianten.

### 2. Manueller Start (`workflow_dispatch`)
Unter **Actions → „Bambu Lab P2S 3D-Druck-Optimierung“ → Run workflow** können folgende Parameter frei gewählt werden:

| Eingabe | Standard | Beschreibung |
|---|---|---|
| `target_path` | `models` | Einzelne Datei oder Ordner (rekursiv) |
| `material` | `ABS` | Material-Preset (`ABS`, `ASA`, `PETG`, `PLA`) |
| `quality` | `industrial` | Qualitätsprofil (`industrial` = 0,12 mm, `standard` = 0,20 mm) |
| `supports` | `auto` | Stützstrukturen (`auto` bei > 1 % Überhang, `on`, `off`) |
| `auto_orient` | `false` | Optionales automatisches Flachlegen (Lay-Flat-Heuristik) |
| `force` | `false` | Bestehende `*_optimiert.3mf`-Varianten neu erzeugen |
| `create_pr` | `true` | Pull Request mit den Ergebnissen erstellen |

---

## Lokale Nutzung (CLI)

### Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Beispiele

```bash
# Einzelne STL-Datei mit Industriequalität (ABS) optimieren
python3 scripts/optimize_p2s.py models/light-large-vs30.stl

# Gesamten Ordner models/ scannen (bereits optimierte Dateien werden übersprungen)
python3 scripts/optimize_p2s.py models/ --report optimization-report.md

# Anderes Material / Qualitätsprofil + automatisches Flachlegen
python3 scripts/optimize_p2s.py models/mein-teil.stl \
  --material PETG \
  --quality standard \
  --auto-orient \
  --report bericht.md

# Nur analysieren (Dry-Run ohne .3mf zu schreiben)
python3 scripts/optimize_p2s.py models/light-large-vs30.stl --dry-run

# Bestehende .3mf-Datei validieren
python3 scripts/optimize_p2s.py --validate-only models/Sprinter_907_Staufach_P2S_ABS_optimiert.3mf
```

---

## Durchgeführte Geometrie- & Qualitätsprüfungen

1. **Mesh-Bereinigung & Reparatur:**
   - Entfernung nicht-finiter Werte, Zusammenführen doppelter Vertices
   - Entfernung doppelter und degenerierter Dreiecke (Fläche ≈ 0)
   - Automatisches Schließen offener Löcher (`fill_holes`) und Prüfung auf Wasserdichtigkeit (Manifold)
   - Normalen- und Winding-Konsistenzprüfung (`fix_normals`)
2. **Ausrichtung & Platzierung auf dem P2S-Druckbett:**
   - Optionales automatisches Flachlegen (`--auto-orient`) nach maximaler Auflagefläche und minimalen Überhängen
   - Zentrierung auf dem P2S-Druckbett (`X = 128 mm`, `Y = 128 mm`) und Erdung auf `Z = 0,00 mm`
3. **Druckbarkeitsdiagnose:**
   - **Bauraumprüfung:** Passung innerhalb 256 × 256 × 256 mm (inkl. Prüfung mit Brim-Zuschlag)
   - **Überhang-Analyse:** Flächenanteil überhängender Flächen (> 45° außerhalb des Druckbettkontakts) und automatische Support-Empfehlung
   - **Dünnwand-Diagnose:** Stichprobenbasierte Wandstärkenschätzung gegen 0,80 mm (2 × 0,40 mm Außenwandbreite bei 0,4 mm Düse)
   - **Teilkörper-Erkennung:** Warnung bei mehreren getrennten Teilkörpern

---

## Bambu Lab P2S Druckprofile & Herkunft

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
