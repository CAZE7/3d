# Bambu Lab P2S ABS Presets

Version-controlled declarative print presets for industrial ABS printing on the **Bambu Lab P2S** (`0.4mm` nozzle, Bambu Studio `02.09.02.65`).

## Files

| File | Purpose |
|---|---|
| `schema.json` | Validation schema defining target values and allowed ranges for all 32 tracked P2S ABS parameters. |
| `abs-industrial-0.20mm.json` | Standard `0.20mm` layer height baseline (`3` walls, `20%` infill, `during_print_exhaust_fan_speed: ["20"]`). |
| `abs-industrial-0.12mm.json` | Fine-detail `0.12mm` layer height baseline (`4` walls, `30%` infill, `during_print_exhaust_fan_speed: ["20"]`). |

## Key Thermal & Mechanical Guardrails

All presets and validated `.3mf` archives enforce the 32 tracked keys in `schema.json`, including:

- **Chamber heat retention**: `during_print_exhaust_fan_speed <= 30%` (preset target `20%`), `additional_cooling_fan_speed = 0%`, `close_fan_the_first_x_layers >= 4`.
- **Bed temperatures**: `textured_plate_temp`, `textured_plate_temp_initial_layer`, `hot_plate_temp`, `hot_plate_temp_initial_layer`, `eng_plate_temp`, and `eng_plate_temp_initial_layer >= 100°C`.
- **Part cooling**: `fan_min_speed = 0%`, `fan_max_speed <= 20%`, `overhang_fan_speed <= 40%`, `overhang_fan_threshold >= 40%`.
- **Dimensional & surface quality**: `filament_shrink = 99.5%`, `enable_arc_fitting = 1`, `filament_scarf_seam_type = contour`.
- **Speed & acceleration**: `outer_wall_speed <= 90 mm/s`, `inner_wall_speed <= 160 mm/s`, `default_acceleration <= 6000 mm/s²`, `outer_wall_acceleration <= 3000 mm/s²`, `top_surface_speed <= 80 mm/s`.
- **Structure & adhesion**: `wall_loops >= 3`, `sparse_infill_density` in `15%..50%`, `top_shell_layers >= 5`, `bottom_shell_layers >= 4`, `brim_type` in `{outer_only, outer_and_inner}`, `brim_width >= 6mm`.

## `ProfileTitle` Metadata Convention

Every `.3mf` archive must keep `<metadata name="ProfileTitle">` in `3D/3dmodel.model` synchronized with its active `Metadata/project_settings.config` values:

```text
<layer_height>mm layer, <wall_loops> walls, <sparse_infill_density> infill
```

Examples:
- `0.2mm layer, 3 walls, 20% infill`
- `0.12mm layer, 4 walls, 30% infill`

## CLI Usage (Python 3 Standard Library Only)

No external Python packages are required. Run commands from the repository root:

### 1. Validate JSON Presets

```bash
python3 tools/p2s_profile.py validate-preset profiles/p2s
```

### 2. Validate `.3mf` Archives

```bash
python3 tools/p2s_profile.py validate models/my_model.3mf
```

Add `--json` for machine-readable output.

### 3. Inject a Preset into a New `.3mf` Variant

Original `.3mf` files are preserved by default. The injector requires a distinct `--output` path and refuses to overwrite an existing output file unless `--force` is explicitly passed:

```bash
python3 tools/p2s_profile.py inject \
  models/original_model.3mf \
  --preset profiles/p2s/abs-industrial-0.20mm.json \
  --output models/original_model_P2S_ABS_0.20mm.3mf
```

The injector merges all preset keys into `Metadata/project_settings.config`, synchronizes `ProfileTitle` in `3D/3dmodel.model` while preserving all XML namespaces and unrelated ZIP entries (meshes, plate thumbnails, auxiliaries), and runs validation on the generated archive.

## Public Repository Guardrail

Do not commit personal data, serial numbers, or printer credentials in any preset JSON or `.3mf` metadata.
