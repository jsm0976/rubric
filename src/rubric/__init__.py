"""rubric — Citation-grounded RAG evaluation, numeric auditing, and A/B diffing."""

from rubric.diagnose import diagnose_run
from rubric.diff import diff_runs
from rubric.loader import EvalRecord, load_records
from rubric.metrics import score_run
from rubric.numeric import check_arithmetic, is_derivable

__version__ = "0.3.0"

__all__ = [
    "EvalRecord",
    "__version__",
    "check_arithmetic",
    "diagnose_run",
    "diff_runs",
    "is_derivable",
    "load_records",
    "score_run",
]
