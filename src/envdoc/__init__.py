"""envdoc - find missing, unused and misspelled environment variables."""

from .checks import Analysis, Finding, analyze
from .fixes import Fix, apply_fixes, plan_fixes
from .scanner import Ref, ScanResult, scan

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "Analysis",
    "Finding",
    "analyze",
    "Fix",
    "apply_fixes",
    "plan_fixes",
    "Ref",
    "ScanResult",
    "scan",
]
