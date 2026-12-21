"""A/B regression diffing between two evaluation runs."""

from __future__ import annotations

from typing import Any


def _delta(after: float | None, before: float | None) -> float | None:
    if after is None or before is None:
        return None
    return after - before


def _passed(row: dict[str, Any]) -> bool | None:
    if row["is_trap"]:
        return bool(row["trap_ok"])
    if row["verdict"] is not None:
        return row["verdict"] == "CORRECT"
    return bool(row["exact"])


def diff_runs(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    label_a: str = "baseline",
    label_b: str = "candidate",
) -> dict[str, Any]:
    """Compare two scored runs and identify regressions, wins, and flipped IDs."""
    oa = baseline["overall"]
    ob = candidate["overall"]
    la = baseline["latency"]
    lb = candidate["latency"]

    metric_keys = [
        "recall",
        "precision",
        "f1",
        "exact_match",
        "penalty_score",
        "strict_acc",
        "soft_acc",
        "trap_defense",
        "trap_strict_defense",
    ]
    overall_deltas = {
        k: {
            "a": oa.get(k),
            "b": ob.get(k),
            "delta": _delta(ob.get(k), oa.get(k)),
        }
        for k in metric_keys
    }

    latency_deltas = {
        k: {
            "a": la[k],
            "b": lb[k],
            "delta": lb[k] - la[k],
        }
        for k in ("mean", "p50", "p90", "p95", "p99", "max")
    }

    # Per-type comparison across shared types.
    type_deltas: dict[str, dict[str, Any]] = {}
    all_types = sorted(set(baseline["by_type"]) | set(candidate["by_type"]))
    for qtype in all_types:
        ta = baseline["by_type"].get(qtype)
        tb = candidate["by_type"].get(qtype)
        if not ta or not tb or ta["kind"] != tb["kind"]:
            continue
        if ta["kind"] == "trap":
            type_deltas[qtype] = {
                "kind": "trap",
                "metric": "trap_rate",
                "a": ta["trap_rate"],
                "b": tb["trap_rate"],
                "delta": tb["trap_rate"] - ta["trap_rate"],
            }
        else:
            key = "strict_acc" if (ta["strict_acc"] is not None and tb["strict_acc"] is not None) else "recall"
            type_deltas[qtype] = {
                "kind": "answerable",
                "metric": key,
                "a": ta[key],
                "b": tb[key],
                "delta": tb[key] - ta[key],
            }

    rows_a = {r["id"]: r for r in baseline["rows"]}
    rows_b = {r["id"]: r for r in candidate["rows"]}
    shared_ids = sorted(set(rows_a) & set(rows_b))
    fixed: list[str] = []
    regressed: list[str] = []
    for qid in shared_ids:
        pa = _passed(rows_a[qid])
        pb = _passed(rows_b[qid])
        if pa is False and pb is True:
            fixed.append(qid)
        elif pa is True and pb is False:
            regressed.append(qid)

    return {
        "labels": {"a": label_a, "b": label_b},
        "overall": overall_deltas,
        "latency": latency_deltas,
        "by_type": type_deltas,
        "shared_count": len(shared_ids),
        "fixed": fixed,
        "regressed": regressed,
        "counts": {
            "over_cite_a": oa["over_cite_count"],
            "over_cite_b": ob["over_cite_count"],
            "false_refusal_a": oa["false_refusal_count"],
            "false_refusal_b": ob["false_refusal_count"],
            "leaks_a": oa["leaks"],
            "leaks_b": ob["leaks"],
            "over_budget_a": oa["over_budget"],
            "over_budget_b": ob["over_budget"],
        },
    }
