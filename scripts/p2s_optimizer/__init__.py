"""Automatisierte 3D-Druck-Optimierungspipeline für den Bambu Lab P2S."""

__version__ = "1.0.0"

from .mesh_analyzer import MeshAnalysisResult, analyze_and_repair_mesh
from .pipeline import OptimizationResult, optimize_file, optimize_path
from .profiles import (
    MATERIAL_PRESETS,
    P2S_BED_CENTER_XY,
    P2S_BUILD_VOLUME_MM,
    P2S_NOZZLE_DIAMETER_MM,
    QUALITY_PROFILES,
    build_project_settings,
)
from .threemf_io import ValidationResult, validate_3mf

__all__ = [
    "__version__",
    "MATERIAL_PRESETS",
    "P2S_BED_CENTER_XY",
    "P2S_BUILD_VOLUME_MM",
    "P2S_NOZZLE_DIAMETER_MM",
    "QUALITY_PROFILES",
    "MeshAnalysisResult",
    "OptimizationResult",
    "ValidationResult",
    "analyze_and_repair_mesh",
    "build_project_settings",
    "optimize_file",
    "optimize_path",
    "validate_3mf",
]
