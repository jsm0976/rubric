"""Failure-mode and error-slice diagnostics for RAG evaluation runs."""

from __future__ import annotations

import re
from typing import Any, Sequence

from rubric.loader import EvalRecord
from rubric.numeric import check_arithmetic

_SOFT_REFUSAL_CUE = re.compile(
    r"(?:규정|조항|근거|기준|내용|명시|조례|지침|혜택)[^.。]{0,22}?"
    r"(?:없습니다|없어|없으며|존재하지\s*않|정해져\s*있지\s*않|정하고\s*있지\s*않|명시되어\s*있지\s*않|명시된\s*바\s*없|확인\s*불가|확인할\s*수\s*없|찾을\s*수\s*없|해당하지\s*않)"
    r"|(?:(?:does|do|is|are)\s+not\s+(?:specify|state|mention|cover|address|provide|contain)|"
    r"(?:doesn't|don't|isn't)\s+(?:specify|state|mention|cover|provide)|"
    r"no\s+(?:explicit\s+)?(?:provision|rule|basis|evidence|regulation|policy|clause|guideline)|"
    r"there\s+is\s+no\s+(?:rule|provision|basis|evidence|policy)|"
    r"(?:cannot|can't|unable\s+to)\s+(?:be\s+)?(?:determined|confirmed|verified|found))",
    re.IGNORECASE,
)


def diagnose_run(
    records: Sequence[EvalRecord],
    scored: dict[str, Any],
    *,
    limit: int = 10,
) -> dict[str, Any]:
    """Summarize actionable failure modes and worst-performing slices."""
    rec_by_id = {r.id: r for r in records}
    rows = scored["rows"]
    p99 = scored["latency"]["p99"]
    budget = scored["overall"]["latency_budget_sec"]

    # Worst slices (sorted ascending by primary score).
    slices: list[dict[str, Any]] = []
    for qtype, info in scored["by_type"].items():
        if info["kind"] == "trap":
            score = float(info["trap_rate"])
            metric = "trap_rate"
        else:
            score = float(info["strict_acc"] if info["strict_acc"] is not None else info["recall"])
            metric = "strict_acc" if info["strict_acc"] is not None else "recall"
        slices.append({"type": qtype, "kind": info["kind"], "metric": metric, "score": score, "count": info["count"]})
    slices.sort(key=lambda s: s["score"])

    # Soft-refusal trap misses: answer says "no rule / not stated", yet cited docs instead of refusing cleanly.
    soft_refusal_misses: list[dict[str, Any]] = []
    other_trap_misses: list[dict[str, Any]] = []
    over_cited: list[dict[str, Any]] = []
    false_refusals: list[dict[str, Any]] = []
    latency_outliers: list[dict[str, Any]] = []
    math_issues: list[dict[str, Any]] = []
    leaks: list[dict[str, Any]] = []

    for row in rows:
        rec = rec_by_id.get(row["id"])
        if rec is None:
            continue

        if row["is_trap"] and not row["trap_ok"]:
            item = {
                "id": rec.id,
                "type": rec.qtype,
                "citations": len(rec.citations),
                "preview": rec.answer.replace("\n", " ")[:120],
            }
            if _SOFT_REFUSAL_CUE.search(rec.answer) and rec.citations:
                soft_refusal_misses.append(item)
            else:
                other_trap_misses.append(item)

        if not row["is_trap"] and row.get("over_cite"):
            excess = len(rec.citations) - (len(rec.gold) + scored["overall"]["over_cite_slack"])
            over_cited.append(
                {
                    "id": rec.id,
                    "type": rec.qtype,
                    "cited": len(rec.citations),
                    "gold": len(rec.gold),
                    "excess": excess,
                }
            )

        if not row["is_trap"] and row.get("false_refusal"):
            false_refusals.append({"id": rec.id, "type": rec.qtype, "question": rec.question[:100]})

        if row["latency_sec"] > budget or (p99 > 0 and row["latency_sec"] >= p99 and row["latency_sec"] > 0):
            latency_outliers.append(
                {
                    "id": rec.id,
                    "type": rec.qtype,
                    "latency_sec": row["latency_sec"],
                    "over_budget": row["latency_sec"] > budget,
                }
            )

        if row["leak"]:
            leaks.append({"id": rec.id, "type": rec.qtype, "citations": rec.citations})

        issues, _ = check_arithmetic(rec.answer)
        if issues:
            math_issues.append(
                {
                    "id": rec.id,
                    "type": rec.qtype,
                    "issues": [
                        {"expression": i.expression, "stated": i.stated, "expected": i.expected}
                        for i in issues
                    ],
                }
            )

    over_cited.sort(key=lambda x: (-x["excess"], -x["cited"]))
    latency_outliers.sort(key=lambda x: -x["latency_sec"])

    return {
        "total": scored["overall"]["total"],
        "worst_slices": slices[:limit],
        "counts": {
            "soft_refusal_trap_misses": len(soft_refusal_misses),
            "other_trap_misses": len(other_trap_misses),
            "over_cited": len(over_cited),
            "false_refusals": len(false_refusals),
            "latency_outliers": len(latency_outliers),
            "over_budget": scored["overall"]["over_budget"],
            "math_issues": len(math_issues),
            "leaks": len(leaks),
        },
        "soft_refusal_trap_misses": soft_refusal_misses[:limit],
        "other_trap_misses": other_trap_misses[:limit],
        "over_cited": over_cited[:limit],
        "false_refusals": false_refusals[:limit],
        "latency_outliers": latency_outliers[:limit],
        "math_issues": math_issues[:limit],
        "leaks": leaks[:limit],
    }
