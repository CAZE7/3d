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

## Bambu Lab P2S ABS-Profile

Versionierte, deklarative Druckprofile für industriellen ABS-Druck auf dem Bambu Lab P2S sowie das Python-CLI zum Validieren und Injizieren von `.3mf`-Dateien liegen unter [`profiles/p2s/`](profiles/p2s/README.md).

## Hinweise

- Dieses Repository ist **öffentlich**. Hochgeladene Dateien und Metadaten können von allen im Internet angesehen und heruntergeladen werden.
- GitHub blockiert einzelne Dateien über 100 MB und zeigt ab 50 MB eine Warnung. Für größere Dateien ist Git LFS eine Option; es hat separate Speicher- und Bandbreitenlimits und muss von den verwendenden Agenten/Clients unterstützt werden.
- Gib Herkunft und Lizenz pro Modell an. Eine fehlende Lizenz bedeutet nicht, dass andere das Modell frei weiterverwenden dürfen.
- Agenten und Werkzeuge können auf dieses Repository zugreifen, sofern sie GitHub- bzw. Internetzugriff haben. Repository-Anweisungen stehen in [`AGENTS.md`](AGENTS.md).
