"""envdoc - find missing, unused and misspelled environment variables."""

from .checks import Analysis, Finding, analyze
from .scanner import Ref, ScanResult, scan

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Analysis",
    "Finding",
    "analyze",
    "Ref",
    "ScanResult",
    "scan",
]
