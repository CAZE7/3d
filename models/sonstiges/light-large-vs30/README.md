# light-large-vs30

3D-Modell `light-large-vs30` (`86,4 × 134,4 × 16,32 mm`, wasserdichtes Mesh mit `7.996` Dreiecken und `4.000` Vertices) inklusive vorkonfigurierter Bambu-Lab-P2S-ABS-Projektvariante. Vorgesehener Einsatzzweck / Fahrzeugkompatibilität: nicht angegeben.

## Dateien

| Datei | Format | Beschreibung |
|---|---|---|
| [`../../light-large-vs30.stl`](../../light-large-vs30.stl) | STL | Unveränderte Original-STL-Quelldatei (`399.884` Bytes) |
| `light-large-vs30_P2S_ABS_optimiert.3mf` | 3MF | Bambu-Lab-P2S-ABS-Druckprojekt, zentriert auf `256 × 256 mm` Druckplatte bei `Z = 0` |

## Druckhinweise

- Drucker: `Bambu Lab P2S 0.4 nozzle` (`Textured PEI Plate`, `256 × 256 mm`)
- Material: `Bambu ABS @BBL P2S` (ABS)
- Düsengröße / Schichthöhe: `0,4 mm` Düse / `0,2 mm` Schichthöhe (`initial_layer_print_height`: `0,2 mm`)
- Einstellungen oder Besonderheiten:
  - Ausrichtung: Standardausrichtung beibehalten (`Z` in `[0,0; 16,32] mm`, flache Auflagefläche bei `Z = 0`); nicht um 180° um die X-Achse drehen (Überhänge > 45° steigen sonst deutlich an).
  - Temperaturen & Schrumpfung: Düse `270 °C` (erste Schicht `260 °C`), Druckbett (`Textured PEI Plate`) `100 °C`, `filament_shrink`: `99.5%`.
  - Haftung: Brim `outer_only`, Breite `8 mm`.
  - Kühlung: `fan_min_speed`: `0%`, `fan_max_speed`: `20%`, `overhang_fan_speed`: `35%`.
  - Struktur: `4` Wandlinien (`wall_loops`), `30%` Infill (`crosshatch`).
  - Stützstrukturen: aktiviert (`enable_support`: `1`), `normal(auto)`, nur auf Druckplatte (`support_on_build_plate_only`: `1`), Schwellwertwinkel `30°` (`support_threshold_angle`: `30`).

## Herkunft und Lizenz

- Autor: nicht angegeben
- Quelle / Original-URL: nicht angegeben
- Lizenz: nicht angegeben
- Änderungen: Unveränderte Originaldatei `models/light-large-vs30.stl` beibehalten; neue Projektvariante `light-large-vs30_P2S_ABS_optimiert.3mf` mit P2S-ABS-Einstellungen (basierend auf der Repository-Referenz `models/Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf`) und diese `README.md` ergänzt.
