# 3D-Druck-Dateien

Eine gemeinsame, öffentlich zugängliche Sammlung für 3D-Druckmodelle und ihre Quelldateien. Lege jedes Modell in einem eigenen Ordner unter `models/` ab.

## Dateien hinzufügen

1. Erstelle einen passenden Ordner, zum Beispiel `models/haushalt/kabelhalter/`.
2. Lade die Modelldatei(en) und nach Möglichkeit eine ausgefüllte `README.md` für das Modell hoch. Eine Vorlage liegt in [`MODEL_TEMPLATE.md`](MODEL_TEMPLATE.md).
3. Bevorzuge Quelldateien und austauschbare Formate wie 3MF, STEP und STL. Lege slicer- oder druckerspezifische Dateien nur dazu, wenn sie für das Modell nützlich sind.

Beispiel:

```text
models/
  haushalt/
    kabelhalter/
      README.md
      kabelhalter.3mf
      kabelhalter.stl
      kabelhalter.step
```

## Automatisierte Bambu Lab P2S Optimierung

Dieses Repository enthält eine **zweistufige, automatisierte Optimierungspipeline** für den **Bambu Lab P2S** (0,4 mm Düse, 256 × 256 × 256 mm Bauraum):

1. **Stufe 1 – CAD- & Python-Struktur-/Geometrie-Optimierung (DfAM):**
   - **Intelligente Druckorientierung (`--auto-orient`):** Bewertet planare Basisflächen, stabile Posen der konvexen Hülle und Kardinalachsen auf maximale Bettauflage, minimale Überhänge (> 45° / > 60°) und geringes Warping-Risiko.
   - **Geometrie- & Struktur-Optimierung:** Wasserdichtheits-Reparatur, sichere Basis-Planarisierung auf `Z = 0`, optionales volumen-erhaltendes Taubin-Smoothing (`--smooth-mesh`), optionale XY/Z-Schrumpfungs- & Bohrungskompensation (`--shrinkage-xy`, `--hole-compensation`), Kerbspannungs- & Warping-Diagnose sowie automatische 3MF-Strukturverstärkungen (Wandlinien, `gyroid`-Infill, breiterer Brim).
   - **CAD- & Hook-Integration:** Unterstützt `.step`/`.stp`-CAD-Dateien über ein optionales CAD-Backend (`cadquery` / `build123d`, inkl. Fillets/Fasen) sowie optionale modellspezifische `optimize.py`-Skripte (streng opt-in via `--allow-model-hooks` gemäß `AGENTS.md`).
2. **Stufe 2 – Bambu Lab P2S Slicer- & 3MF-Packaging:**
   - Verpackt die optimierte Geometrie mit referenzgeprüften P2S-Druckeinstellungen (Basis: `Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf`) als Bambu-Studio-/OrcaSlicer-kompatible `.3mf` und validiert das Archiv automatisch. Originaldateien werden dabei **niemals** überschrieben.

- **Automatisch per GitHub Actions:** Neue oder geänderte `.stl`-, `.3mf`- und `.step`/`.stp`-Dateien unter `models/**` werden automatisch optimiert, validiert und per Pull Request bereitgestellt.
- **Manuell & lokal nutzbar:** Über **Actions → „Bambu Lab P2S 3D-Druck-Optimierung“** (mit Material `ABS`/`ASA`/`PETG`/`PLA`, Qualität `industrial`/`standard` und DfAM-Optionen) oder lokal via `python3 scripts/optimize_p2s.py models/<datei>.stl --auto-orient`.

Ausführliche Dokumentation, DfAM-Details, Hook-Vorlage, Profiltabellen und CLI-Beispiele findest du in [`docs/P2S_OPTIMIERUNG.md`](docs/P2S_OPTIMIERUNG.md).

## Hinweise

- Dieses Repository ist **öffentlich**. Hochgeladene Dateien und Metadaten können von allen im Internet angesehen und heruntergeladen werden.
- GitHub blockiert einzelne Dateien über 100 MB und zeigt ab 50 MB eine Warnung. Für größere Dateien ist Git LFS eine Option; es hat separate Speicher- und Bandbreitenlimits und muss von den verwendenden Agenten/Clients unterstützt werden.
- Gib Herkunft und Lizenz pro Modell an. Eine fehlende Lizenz bedeutet nicht, dass andere das Modell frei weiterverwenden dürfen.
- Agenten und Werkzeuge können auf dieses Repository zugreifen, sofern sie GitHub- bzw. Internetzugriff haben. Repository-Anweisungen stehen in [`AGENTS.md`](AGENTS.md).
