"""rubric — Citation-grounded RAG evaluation, numeric auditing, and A/B diffing."""

from rubric.citations import load_aliases
from rubric.diagnose import diagnose_run
from rubric.diff import diff_runs
from rubric.loader import EvalRecord, load_records
from rubric.metrics import score_run
from rubric.numeric import check_arithmetic, is_derivable
from rubric.report import render_diff_pr_comment

__version__ = "0.4.0"

__all__ = [
    "EvalRecord",
    "__version__",
    "check_arithmetic",
    "diagnose_run",
    "diff_runs",
    "is_derivable",
    "load_aliases",
    "load_records",
    "render_diff_pr_comment",
    "score_run",
]
