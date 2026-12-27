"""Bambu Lab P2S Drucker-, Qualitäts- und Materialprofile.

Die Basis-Konfiguration sowie das Qualitätsprofil ``industrial`` und das
Materialprofil ``ABS`` stammen direkt aus der im Repository geprüften
Referenzdatei ``models/Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf``.
Das Profil ``standard`` basiert auf ``models/Sprinter_907_Staufach_P2S_ABS_optimiert.3mf``.
Weitere Materialprofile (ASA, PETG, PLA) sind davon abgeleitet und im Bericht
transparent als abgeleitet gekennzeichnet.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

P2S_PRINTER_MODEL = "Bambu Lab P2S"
P2S_PRINTER_SETTINGS_ID = "Bambu Lab P2S 0.4 nozzle"
P2S_NOZZLE_DIAMETER_MM = 0.4
P2S_BUILD_VOLUME_MM = (256.0, 256.0, 256.0)
P2S_BED_CENTER_XY = (128.0, 128.0)

TEMPLATE_PATH = Path(__file__).parent / "templates" / "p2s_base_project_settings.json"


@dataclass(frozen=True)
class QualityProfile:
    name: str
    label_de: str
    provenance_de: str
    overrides: dict[str, Any]


@dataclass(frozen=True)
class MaterialPreset:
    name: str
    label_de: str
    provenance_de: str
    default_brim_width_mm: float
    overrides: dict[str, Any]


QUALITY_PROFILES: dict[str, QualityProfile] = {
    "industrial": QualityProfile(
        name="industrial",
        label_de="Industriequalität (0,12 mm Schichthöhe, 4 Wände, 30 % Crosshatch)",
        provenance_de=(
            "Referenzgeprüft aus "
            "`models/Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf`"
        ),
        overrides={
            "layer_height": "0.12",
            "initial_layer_print_height": "0.2",
            "wall_loops": "4",
            "wall_generator": "arachne",
            "wall_sequence": "inner wall/outer wall",
            "precise_outer_wall": "1",
            "outer_wall_line_width": "0.40",
            "inner_wall_line_width": "0.45",
            "top_surface_line_width": "0.38",
            "sparse_infill_density": "30%",
            "sparse_infill_pattern": "crosshatch",
            "top_shell_layers": "9",
            "bottom_shell_layers": "7",
            "top_shell_thickness": "1.1",
            "top_surface_pattern": "monotonicline",
            "bottom_surface_pattern": "monotonic",
            "seam_position": "aligned",
            "seam_slope_type": "contour",
            "enable_arc_fitting": "1",
            "resolution": "0.008",
            "reduce_crossing_wall": "1",
            "enable_prime_tower": "0",
            "brim_type": "outer_only",
            "brim_width": "8",
            "brim_object_gap": "0.1",
            "elefant_foot_compensation": "0.15",
            "default_acceleration": ["6000"],
            "outer_wall_acceleration": ["2500"],
            "top_surface_acceleration": ["1500"],
            "outer_wall_speed": ["75"],
            "inner_wall_speed": ["140"],
            "sparse_infill_speed": ["200"],
            "internal_solid_infill_speed": ["200"],
            "top_surface_speed": ["60"],
            "initial_layer_speed": ["35"],
            "initial_layer_infill_speed": ["70"],
            "bridge_speed": ["35"],
            "support_type": "normal(auto)",
            "support_style": "snug",
            "support_on_build_plate_only": "1",
            "support_threshold_angle": "25",
            "support_base_pattern": "rectilinear",
            "support_interface_pattern": "rectilinear",
            "support_interface_top_layers": "3",
            "support_interface_spacing": "0.18",
            "support_top_z_distance": "0.18",
            "support_bottom_z_distance": "0.18",
            "support_object_xy_distance": "0.4",
        },
    ),
    "standard": QualityProfile(
        name="standard",
        label_de="Standard-Präzision (0,20 mm Schichthöhe, 3 Wände, 15 % Crosshatch)",
        provenance_de=(
            "Referenzgeprüft aus "
            "`models/Sprinter_907_Staufach_P2S_ABS_optimiert.3mf`"
        ),
        overrides={
            "layer_height": "0.2",
            "initial_layer_print_height": "0.2",
            "wall_loops": "3",
            "wall_generator": "arachne",
            "wall_sequence": "inner wall/outer wall",
            "precise_outer_wall": "1",
            "outer_wall_line_width": "0.42",
            "inner_wall_line_width": "0.45",
            "top_surface_line_width": "0.42",
            "sparse_infill_density": "15%",
            "sparse_infill_pattern": "crosshatch",
            "top_shell_layers": "5",
            "bottom_shell_layers": "4",
            "top_shell_thickness": "1",
            "top_surface_pattern": "monotonicline",
            "bottom_surface_pattern": "monotonic",
            "seam_position": "aligned",
            "seam_slope_type": "none",
            "enable_arc_fitting": "0",
            "resolution": "0.012",
            "reduce_crossing_wall": "1",
            "enable_prime_tower": "0",
            "brim_type": "outer_only",
            "brim_width": "6",
            "brim_object_gap": "0.1",
            "elefant_foot_compensation": "0.15",
            "default_acceleration": ["10000"],
            "outer_wall_acceleration": ["4000"],
            "top_surface_acceleration": ["2000"],
            "outer_wall_speed": ["110"],
            "inner_wall_speed": ["200"],
            "sparse_infill_speed": ["200"],
            "internal_solid_infill_speed": ["200"],
            "top_surface_speed": ["100"],
            "initial_layer_speed": ["30"],
            "initial_layer_infill_speed": ["60"],
            "bridge_speed": ["35"],
            "support_type": "normal(auto)",
            "support_style": "snug",
            "support_on_build_plate_only": "1",
            "support_threshold_angle": "25",
            "support_base_pattern": "rectilinear",
            "support_interface_pattern": "rectilinear",
            "support_interface_top_layers": "3",
            "support_interface_spacing": "0.18",
            "support_top_z_distance": "0.18",
            "support_bottom_z_distance": "0.18",
            "support_object_xy_distance": "0.4",
        },
    ),
}


MATERIAL_PRESETS: dict[str, MaterialPreset] = {
    "ABS": MaterialPreset(
        name="ABS",
        label_de="Bambu ABS @BBL P2S (270 °C Düse / 100 °C Druckbett, geringe Kühlung)",
        provenance_de=(
            "Referenzgeprüft aus "
            "`models/Sprinter_Dashboard_Hatch_Prop_V2_P2S_ABS_optimiert PERFEKT.3mf`"
        ),
        default_brim_width_mm=8.0,
        overrides={
            "filament_type": ["ABS"],
            "filament_settings_id": ["Bambu ABS @BBL P2S"],
            "filament_vendor": ["Bambu Lab"],
            "nozzle_temperature": ["270"],
            "nozzle_temperature_initial_layer": ["260"],
            "hot_plate_temp": ["100"],
            "hot_plate_temp_initial_layer": ["100"],
            "textured_plate_temp": ["100"],
            "textured_plate_temp_initial_layer": ["100"],
            "eng_plate_temp": ["100"],
            "eng_plate_temp_initial_layer": ["100"],
            "fan_min_speed": ["0"],
            "fan_max_speed": ["20"],
            "overhang_fan_speed": ["35"],
            "overhang_fan_threshold": ["50%"],
            "close_fan_the_first_x_layers": ["4"],
            "additional_cooling_fan_speed": ["0"],
            "optional_cooling_fan_speed": ["0"],
            "slow_down_layer_time": ["12"],
            "slow_down_min_speed": ["15"],
            "no_slow_down_for_cooling_on_outwalls": ["1"],
            "filament_shrink": ["99.5%"],
            "filament_scarf_seam_type": ["contour"],
        },
    ),
    "ASA": MaterialPreset(
        name="ASA",
        label_de="Bambu ASA @BBL P2S (265 °C Düse / 100 °C Druckbett, geringe Kühlung)",
        provenance_de=(
            "Abgeleitet vom P2S-ABS-Referenzprofil (kein separates ASA-Referenzprojekt im Repo; "
            "vor Seriendruck ggf. im Slicer prüfen)"
        ),
        default_brim_width_mm=8.0,
        overrides={
            "filament_type": ["ASA"],
            "filament_settings_id": ["Bambu ASA @BBL P2S"],
            "filament_vendor": ["Bambu Lab"],
            "nozzle_temperature": ["265"],
            "nozzle_temperature_initial_layer": ["260"],
            "hot_plate_temp": ["100"],
            "hot_plate_temp_initial_layer": ["100"],
            "textured_plate_temp": ["100"],
            "textured_plate_temp_initial_layer": ["100"],
            "eng_plate_temp": ["100"],
            "eng_plate_temp_initial_layer": ["100"],
            "fan_min_speed": ["0"],
            "fan_max_speed": ["20"],
            "overhang_fan_speed": ["35"],
            "overhang_fan_threshold": ["50%"],
            "close_fan_the_first_x_layers": ["4"],
            "additional_cooling_fan_speed": ["0"],
            "optional_cooling_fan_speed": ["0"],
            "slow_down_layer_time": ["12"],
            "slow_down_min_speed": ["15"],
            "no_slow_down_for_cooling_on_outwalls": ["1"],
            "filament_shrink": ["99.5%"],
            "filament_scarf_seam_type": ["contour"],
        },
    ),
    "PETG": MaterialPreset(
        name="PETG",
        label_de="Bambu PETG HF @BBL P2S (255 °C Düse / 70 °C Druckbett, moderate Kühlung)",
        provenance_de=(
            "Abgeleitet für Bambu Lab P2S (kein separates PETG-Referenzprojekt im Repo; "
            "vor Seriendruck ggf. im Slicer prüfen)"
        ),
        default_brim_width_mm=5.0,
        overrides={
            "filament_type": ["PETG"],
            "filament_settings_id": ["Bambu PETG HF @BBL P2S"],
            "filament_vendor": ["Bambu Lab"],
            "nozzle_temperature": ["255"],
            "nozzle_temperature_initial_layer": ["250"],
            "hot_plate_temp": ["70"],
            "hot_plate_temp_initial_layer": ["70"],
            "textured_plate_temp": ["70"],
            "textured_plate_temp_initial_layer": ["70"],
            "eng_plate_temp": ["70"],
            "eng_plate_temp_initial_layer": ["70"],
            "fan_min_speed": ["10"],
            "fan_max_speed": ["40"],
            "overhang_fan_speed": ["60"],
            "overhang_fan_threshold": ["50%"],
            "close_fan_the_first_x_layers": ["3"],
            "additional_cooling_fan_speed": ["0"],
            "optional_cooling_fan_speed": ["0"],
            "slow_down_layer_time": ["10"],
            "slow_down_min_speed": ["20"],
            "no_slow_down_for_cooling_on_outwalls": ["1"],
            "filament_shrink": ["100%"],
            "filament_scarf_seam_type": ["contour"],
        },
    ),
    "PLA": MaterialPreset(
        name="PLA",
        label_de="Bambu PLA Basic @BBL P2S (220 °C Düse / 55 °C Druckbett, volle Kühlung)",
        provenance_de=(
            "Abgeleitet für Bambu Lab P2S (kein separates PLA-Referenzprojekt im Repo; "
            "vor Seriendruck ggf. im Slicer prüfen)"
        ),
        default_brim_width_mm=5.0,
        overrides={
            "filament_type": ["PLA"],
            "filament_settings_id": ["Bambu PLA Basic @BBL P2S"],
            "filament_vendor": ["Bambu Lab"],
            "nozzle_temperature": ["220"],
            "nozzle_temperature_initial_layer": ["220"],
            "hot_plate_temp": ["55"],
            "hot_plate_temp_initial_layer": ["55"],
            "textured_plate_temp": ["55"],
            "textured_plate_temp_initial_layer": ["55"],
            "eng_plate_temp": ["55"],
            "eng_plate_temp_initial_layer": ["55"],
            "fan_min_speed": ["60"],
            "fan_max_speed": ["100"],
            "overhang_fan_speed": ["100"],
            "overhang_fan_threshold": ["25%"],
            "close_fan_the_first_x_layers": ["1"],
            "additional_cooling_fan_speed": ["70"],
            "optional_cooling_fan_speed": ["0"],
            "slow_down_layer_time": ["8"],
            "slow_down_min_speed": ["20"],
            "no_slow_down_for_cooling_on_outwalls": ["0"],
            "filament_shrink": ["100%"],
            "filament_scarf_seam_type": ["contour"],
        },
    ),
}


def load_base_project_settings() -> dict[str, Any]:
    """Lädt das aus dem P2S-Referenzprojekt extrahierte Basis-Konfigurations-JSON."""
    with TEMPLATE_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def build_project_settings(
    material: str = "ABS",
    quality: str = "industrial",
    enable_support: bool = True,
    extra_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Erstellt eine vollständige Bambu-Studio-Konfiguration für den Bambu Lab P2S."""
    material_key = material.upper()
    quality_key = quality.lower()

    if material_key not in MATERIAL_PRESETS:
        supported = ", ".join(sorted(MATERIAL_PRESETS))
        raise ValueError(f"Unbekanntes Material '{material}'. Unterstützt: {supported}")
    if quality_key not in QUALITY_PROFILES:
        supported = ", ".join(sorted(QUALITY_PROFILES))
        raise ValueError(f"Unbekanntes Qualitätsprofil '{quality}'. Unterstützt: {supported}")

    settings = load_base_project_settings()
    quality_profile = QUALITY_PROFILES[quality_key]
    material_preset = MATERIAL_PRESETS[material_key]

    settings.update(copy.deepcopy(quality_profile.overrides))
    settings.update(copy.deepcopy(material_preset.overrides))

    # Materialspezifische Brim-Breite anwenden, wenn kleiner als Qualitäts-Standard
    if material_key in {"PETG", "PLA"}:
        settings["brim_width"] = str(int(material_preset.default_brim_width_mm))

    settings["enable_support"] = "1" if enable_support else "0"

    # Optionale DfAM-Strukturverstärkungen (z. B. zusätzliche Wandlinien, Gyroid-Infill, Brim, XY-Hole-Comp)
    applied_extra_keys: set[str] = set()
    if extra_overrides:
        for k, v in extra_overrides.items():
            settings[k] = copy.deepcopy(v)
            applied_extra_keys.add(k)

    # Sicherstellen, dass die P2S-Maschinendefinition unverändert erhalten bleibt
    settings["printer_model"] = P2S_PRINTER_MODEL
    settings["printer_settings_id"] = P2S_PRINTER_SETTINGS_ID
    settings["printable_area"] = ["0x0", "256x0", "256x256", "0x256"]
    settings["printable_height"] = str(int(P2S_BUILD_VOLUME_MM[2]))
    settings["nozzle_diameter"] = [str(P2S_NOZZLE_DIAMETER_MM)]
    settings["curr_bed_type"] = "Textured PEI Plate"

    # `different_settings_to_system` sauber nachführen
    process_keys = sorted(
        set(quality_profile.overrides.keys()) | {"enable_support"} | applied_extra_keys
    )
    filament_keys = sorted(
        k for k in material_preset.overrides.keys()
        if k not in {"filament_type", "filament_settings_id", "filament_vendor"}
    )
    settings["different_settings_to_system"] = [
        ";".join(process_keys),
        "",
        ";".join(filament_keys),
    ]

    return settings
