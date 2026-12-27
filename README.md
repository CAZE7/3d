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

Dieses Repository enthält eine automatisierte Optimierungspipeline für den **Bambu Lab P2S** (0,4 mm Düse, 256 × 256 × 256 mm Bauraum):

- **Automatisch per GitHub Actions:** Neue oder geänderte `.stl`- und `.3mf`-Dateien unter `models/**` werden automatisch auf Geometriefehler geprüft, repariert, auf dem P2S-Druckbett zentriert/geerdet, mit industrietauglichen P2S-Druckeinstellungen (Basis: `Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf`) als `.3mf` verpackt und per Pull Request bereitgestellt. Originaldateien werden dabei **niemals** überschrieben.
- **Manuell & lokal nutzbar:** Über **Actions → „Bambu Lab P2S 3D-Druck-Optimierung“** (mit Auswahl von Material `ABS`/`ASA`/`PETG`/`PLA` und Qualitätsprofil `industrial`/`standard`) oder lokal via `python3 scripts/optimize_p2s.py models/<datei>.stl`.

Ausführliche Dokumentation, Profiltabellen und CLI-Beispiele findest du in [`docs/P2S_OPTIMIERUNG.md`](docs/P2S_OPTIMIERUNG.md).

## Hinweise

- Dieses Repository ist **öffentlich**. Hochgeladene Dateien und Metadaten können von allen im Internet angesehen und heruntergeladen werden.
- GitHub blockiert einzelne Dateien über 100 MB und zeigt ab 50 MB eine Warnung. Für größere Dateien ist Git LFS eine Option; es hat separate Speicher- und Bandbreitenlimits und muss von den verwendenden Agenten/Clients unterstützt werden.
- Gib Herkunft und Lizenz pro Modell an. Eine fehlende Lizenz bedeutet nicht, dass andere das Modell frei weiterverwenden dürfen.
- Agenten und Werkzeuge können auf dieses Repository zugreifen, sofern sie GitHub- bzw. Internetzugriff haben. Repository-Anweisungen stehen in [`AGENTS.md`](AGENTS.md).
