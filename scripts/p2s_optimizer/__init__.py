"""Automatisierte 3D-Druck-Optimierungspipeline für den Bambu Lab P2S."""

__version__ = "1.1.0"

from .cad_backend import (
    CadBackendUnavailableError,
    CadLoadResult,
    CadOptions,
    ModelHookContext,
    ModelHookReport,
    detect_cad_backend,
    load_and_optimize_step,
)
from .dfam_optimizer import (
    DfamConfig,
    DfamOptimizationSummary,
    OrientationEvaluation,
    StructuralDiagnostics,
    analyze_structural_dfam,
    evaluate_and_select_orientation,
)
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
    "CadBackendUnavailableError",
    "CadLoadResult",
    "CadOptions",
    "DfamConfig",
    "DfamOptimizationSummary",
    "MeshAnalysisResult",
    "ModelHookContext",
    "ModelHookReport",
    "OptimizationResult",
    "OrientationEvaluation",
    "StructuralDiagnostics",
    "ValidationResult",
    "analyze_and_repair_mesh",
    "analyze_structural_dfam",
    "build_project_settings",
    "detect_cad_backend",
    "evaluate_and_select_orientation",
    "load_and_optimize_step",
    "optimize_file",
    "optimize_path",
    "validate_3mf",
]
