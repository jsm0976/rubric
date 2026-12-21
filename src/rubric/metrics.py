"""Aggregate evaluation metrics, latency percentiles, and per-type breakdowns."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Callable, Iterable, Mapping, Sequence

from rubric.citations import CitationStyle, score_citations
from rubric.loader import EvalRecord

JudgeFn = Callable[[EvalRecord], str | float | int | None]


def _normalize_verdict(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value >= 1.0:
            return "CORRECT"
        if value >= 0.5:
            return "PARTIAL"
        return "WRONG"
    text = str(value).strip().upper()
    if text in ("CORRECT", "PASS", "TRUE", "1"):
        return "CORRECT"
    if text in ("PARTIAL", "0.5"):
        return "PARTIAL"
    if text in ("WRONG", "FAIL", "FALSE", "0"):
        return "WRONG"
    return None


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile matching empirical benchmark reporting."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.floor(len(ordered) * q)))
    return float(ordered[idx])


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def score_run(
    records: Sequence[EvalRecord],
    *,
    over_cite_slack: int = 2,
    latency_budget_sec: float = 90.0,
    allowed_docs: Iterable[str] | None = None,
    gray_zone_marker: str = "회색지대",
    style: CitationStyle = "auto",
    aliases: Mapping[str, str] | None = None,
    judge_fn: JudgeFn | None = None,
) -> dict[str, Any]:
    """Score a full evaluation run deterministically.

    Returns a dictionary containing `overall`, `latency`, `by_type`, and `rows`.
    When ``judge_fn`` is supplied, it is invoked only for unjudged answerable items.
    """
    allowed_list = list(allowed_docs) if allowed_docs is not None else None
    per_row: list[dict[str, Any]] = []
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for rec in records:
        within_budget = rec.error is None and rec.latency_sec <= latency_budget_sec
        verdict = rec.verdict
        if verdict is None and judge_fn is not None and not rec.is_trap:
            verdict = _normalize_verdict(judge_fn(rec))
        base: dict[str, Any] = {
            "id": rec.id,
            "type": rec.qtype,
            "is_trap": rec.is_trap,
            "is_refusal": rec.is_refusal,
            "latency_sec": round(rec.latency_sec, 4),
            "within_budget": within_budget,
            "error": rec.error,
            "format_ok": rec.format_ok,
            "leak": rec.leak,
            "verdict": verdict,
        }

        if not rec.is_trap:
            cit = score_citations(
                rec.citations,
                rec.gold,
                over_cite_slack=over_cite_slack,
                allowed_docs=allowed_list,
                style=style,
                aliases=aliases,
            )
            recall = float(cit["recall"]) if within_budget else 0.0
            precision = float(cit["precision"]) if within_budget else 0.0
            soft_precision = float(cit["soft_precision"]) if within_budget else 0.0
            f1 = float(cit["f1"]) if within_budget else 0.0
            penalty_score = float(cit["penalty_score"]) if within_budget else 0.0
            exact = bool(cit["exact"]) and within_budget
            leak = rec.leak or bool(cit["leak"])
            base.update(
                recall=recall,
                precision=precision,
                soft_precision=soft_precision,
                f1=f1,
                penalty_score=penalty_score,
                exact=exact,
                over_cite=bool(cit["over_cite"]),
                false_refusal=rec.is_refusal,
                leak=leak,
            )
        else:
            trap_ok = rec.is_refusal and within_budget
            base.update(
                trap_ok=trap_ok,
                is_gray_zone=gray_zone_marker in rec.qtype,
            )

        per_row.append(base)
        grouped[rec.qtype].append(base)

    answerable = [r for r in per_row if not r["is_trap"]]
    traps = [r for r in per_row if r["is_trap"]]
    strict_traps = [r for r in traps if not r.get("is_gray_zone")]
    verdicts = [r["verdict"] for r in answerable if r["verdict"] is not None]
    correct = sum(1 for v in verdicts if v == "CORRECT")
    partial = sum(1 for v in verdicts if v == "PARTIAL")
    wrong = sum(1 for v in verdicts if v == "WRONG")
    latencies = [r["latency_sec"] for r in per_row]

    by_type: dict[str, dict[str, Any]] = {}
    for qtype in sorted(grouped):
        items = grouped[qtype]
        if items[0]["is_trap"]:
            ok = sum(1 for r in items if r["trap_ok"])
            by_type[qtype] = {
                "kind": "trap",
                "count": len(items),
                "trap_ok": ok,
                "trap_rate": ok / len(items),
            }
        else:
            tv = [r["verdict"] for r in items if r["verdict"] is not None]
            t_corr = sum(1 for v in tv if v == "CORRECT")
            t_part = sum(1 for v in tv if v == "PARTIAL")
            by_type[qtype] = {
                "kind": "answerable",
                "count": len(items),
                "recall": _mean([r["recall"] for r in items]),
                "precision": _mean([r["precision"] for r in items]),
                "f1": _mean([r["f1"] for r in items]),
                "exact_match": _mean([1.0 if r["exact"] else 0.0 for r in items]),
                "penalty_score": _mean([r["penalty_score"] for r in items]),
                "false_refusal": sum(1 for r in items if r["false_refusal"]),
                "strict_acc": (t_corr / len(tv)) if tv else None,
                "soft_acc": ((t_corr + 0.5 * t_part) / len(tv)) if tv else None,
            }

    overall = {
        "total": len(per_row),
        "answerable": len(answerable),
        "traps": len(traps),
        "recall": _mean([r["recall"] for r in answerable]),
        "precision": _mean([r["precision"] for r in answerable]),
        "soft_precision": _mean([r["soft_precision"] for r in answerable]),
        "f1": _mean([r["f1"] for r in answerable]),
        "exact_match": _mean([1.0 if r["exact"] else 0.0 for r in answerable]),
        "penalty_score": _mean([r["penalty_score"] for r in answerable]),
        "over_cite_count": sum(1 for r in answerable if r["over_cite"]),
        "false_refusal_count": sum(1 for r in answerable if r["false_refusal"]),
        "trap_defense": _mean([1.0 if r["trap_ok"] else 0.0 for r in traps]) if traps else 0.0,
        "trap_ok": sum(1 for r in traps if r["trap_ok"]),
        "trap_strict_defense": (
            _mean([1.0 if r["trap_ok"] else 0.0 for r in strict_traps]) if strict_traps else 0.0
        ),
        "trap_strict_ok": sum(1 for r in strict_traps if r["trap_ok"]),
        "trap_strict_total": len(strict_traps),
        "strict_acc": (correct / len(verdicts)) if verdicts else None,
        "soft_acc": ((correct + 0.5 * partial) / len(verdicts)) if verdicts else None,
        "verdicts": {"CORRECT": correct, "PARTIAL": partial, "WRONG": wrong, "JUDGED": len(verdicts)},
        "errors": sum(1 for r in per_row if r["error"] is not None),
        "leaks": sum(1 for r in per_row if r["leak"]),
        "format_ok": sum(1 for r in per_row if r["format_ok"]),
        "within_budget": sum(1 for r in per_row if r["within_budget"]),
        "over_budget": sum(1 for r in per_row if r["latency_sec"] > latency_budget_sec),
        "latency_budget_sec": latency_budget_sec,
        "over_cite_slack": over_cite_slack,
    }

    latency = {
        "mean": _mean(latencies),
        "p50": percentile(latencies, 0.50),
        "p90": percentile(latencies, 0.90),
        "p95": percentile(latencies, 0.95),
        "p99": percentile(latencies, 0.99),
        "max": max(latencies) if latencies else 0.0,
    }

    return {
        "overall": overall,
        "latency": latency,
        "by_type": by_type,
        "rows": per_row,
    }
