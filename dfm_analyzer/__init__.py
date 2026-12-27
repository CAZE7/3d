"""Automated DFM geometry analyzer for 3MF and STL 3D print models."""

__version__ = "1.0.0"

from .analyzer import analyze_path
from .config import load_config
from .reporting import to_json, to_markdown

__all__ = ["__version__", "analyze_path", "load_config", "to_json", "to_markdown"]
