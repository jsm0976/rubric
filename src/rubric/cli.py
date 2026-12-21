"""Command-line interface for rubric."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from rubric.citations import load_aliases
from rubric.diagnose import diagnose_run
from rubric.diff import diff_runs
from rubric.loader import load_records
from rubric.metrics import score_run
from rubric.numeric import check_arithmetic
from rubric.report import (
    render_diagnose_markdown,
    render_diff_html,
    render_diff_markdown,
    render_diff_pr_comment,
    render_score_html,
    render_score_markdown,
)


def _write_or_print(content: str, out_path: str | None) -> None:
    if out_path:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        print(f"wrote {dest}")
    else:
        sys.stdout.write(content)


def _eval_diff_gates(diff: dict, args: argparse.Namespace) -> list[str]:
    failures: list[str] = []
    max_reg = 0 if args.fail_on_regression and args.max_regressions is None else args.max_regressions
    if max_reg is not None and len(diff["regressed"]) > max_reg:
        failures.append(f"regressed IDs {len(diff['regressed'])} > max allowed {max_reg}")

    if args.min_recall_delta is not None:
        rd = diff["overall"]["recall"]["delta"]
        if rd is not None and rd * 100.0 < args.min_recall_delta:
            failures.append(f"recall delta {rd * 100:+.2f} pp < min {args.min_recall_delta:+.2f} pp")

    if args.min_trap_delta is not None:
        td = diff["overall"]["trap_defense"]["delta"]
        if td is not None and td * 100.0 < args.min_trap_delta:
            failures.append(f"trap defense delta {td * 100:+.2f} pp < min {args.min_trap_delta:+.2f} pp")

    if args.max_p95_delta is not None:
        pd = diff["latency"]["p95"]["delta"]
        if pd > args.max_p95_delta:
            failures.append(f"p95 latency delta {pd:+.2f}s > max {args.max_p95_delta:+.2f}s")

    return failures


def _eval_score_gates(scored: dict, args: argparse.Namespace) -> list[str]:
    failures: list[str] = []
    o = scored["overall"]
    if args.min_recall is not None and o["recall"] * 100.0 < args.min_recall:
        failures.append(f"recall {o['recall'] * 100:.2f}% < min {args.min_recall:.2f}%")
    if args.min_trap is not None and o["trap_defense"] * 100.0 < args.min_trap:
        failures.append(f"trap defense {o['trap_defense'] * 100:.2f}% < min {args.min_trap:.2f}%")
    if args.max_leaks is not None and o["leaks"] > args.max_leaks:
        failures.append(f"leaks {o['leaks']} > max {args.max_leaks}")
    return failures


def _cmd_score(args: argparse.Namespace) -> int:
    records = load_records(args.input)
    allowed = [x.strip() for x in args.allow_doc.split(",") if x.strip()] if args.allow_doc else None
    aliases = load_aliases(args.aliases) if args.aliases else None
    scored = score_run(
        records,
        over_cite_slack=args.slack,
        latency_budget_sec=args.budget,
        allowed_docs=allowed,
        style=args.style,
        aliases=aliases,
    )
    title = args.title or f"rubric score — {Path(args.input).name}"

    if args.format == "json":
        payload = {k: v for k, v in scored.items() if k != "rows"} if args.compact else scored
        _write_or_print(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", args.out)
    elif args.format == "html":
        _write_or_print(render_score_html(scored, title=title), args.out)
    else:
        _write_or_print(render_score_markdown(scored, title=title), args.out)

    failures = _eval_score_gates(scored, args)
    if failures:
        for f in failures:
            print(f"[GATE FAIL] {f}", file=sys.stderr)
        return 1
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    rec_a = load_records(args.baseline)
    rec_b = load_records(args.candidate)
    aliases = load_aliases(args.aliases) if args.aliases else None
    score_a = score_run(rec_a, over_cite_slack=args.slack, latency_budget_sec=args.budget, style=args.style, aliases=aliases)
    score_b = score_run(rec_b, over_cite_slack=args.slack, latency_budget_sec=args.budget, style=args.style, aliases=aliases)
    diff = diff_runs(
        score_a,
        score_b,
        label_a=args.label_a or Path(args.baseline).stem,
        label_b=args.label_b or Path(args.candidate).stem,
    )
    if args.format == "json":
        _write_or_print(json.dumps(diff, ensure_ascii=False, indent=2) + "\n", args.out)
    elif args.format == "html":
        _write_or_print(render_diff_html(diff, title=args.title), args.out)
    elif args.format == "pr":
        _write_or_print(render_diff_pr_comment(diff), args.out)
    else:
        _write_or_print(render_diff_markdown(diff), args.out)

    failures = _eval_diff_gates(diff, args)
    if failures:
        for f in failures:
            print(f"[GATE FAIL] {f}", file=sys.stderr)
        return 1
    return 0


def _cmd_diagnose(args: argparse.Namespace) -> int:
    records = load_records(args.input)
    allowed = [x.strip() for x in args.allow_doc.split(",") if x.strip()] if args.allow_doc else None
    aliases = load_aliases(args.aliases) if args.aliases else None
    scored = score_run(
        records,
        over_cite_slack=args.slack,
        latency_budget_sec=args.budget,
        allowed_docs=allowed,
        style=args.style,
        aliases=aliases,
    )
    diag = diagnose_run(records, scored, limit=args.limit)
    if args.format == "json":
        _write_or_print(json.dumps(diag, ensure_ascii=False, indent=2) + "\n", args.out)
    else:
        title = args.title or f"rubric diagnostics — {Path(args.input).name}"
        _write_or_print(render_diagnose_markdown(diag, title=title), args.out)
    return 0


def _cmd_audit_math(args: argparse.Namespace) -> int:
    records = load_records(args.input)
    flagged = []
    for rec in records:
        issues, _ = check_arithmetic(rec.answer)
        if issues:
            flagged.append(
                {
                    "id": rec.id,
                    "type": rec.qtype,
                    "issues": [
                        {"expression": i.expression, "stated": i.stated, "expected": i.expected}
                        for i in issues
                    ],
                }
            )

    if args.format == "json":
        _write_or_print(json.dumps({"checked": len(records), "flagged": flagged}, ensure_ascii=False, indent=2) + "\n", args.out)
    else:
        lines = [
            f"# rubric math audit — {Path(args.input).name}",
            "",
            f"- **Checked:** {len(records)} answers · **Flagged:** {len(flagged)}",
        ]
        for entry in flagged[: args.limit]:
            details = "; ".join(
                f"`{i['expression']}` stated `{i['stated']}` (expected `{i['expected']}`)"
                for i in entry["issues"]
            )
            lines.append(f"- **{entry['id']}** ({entry['type']}): {details}")
        _write_or_print("\n".join(lines) + "\n", args.out)
    return 0


def _add_scoring_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--slack", type=int, default=2, help="Allowed extra citations before penalty (default: 2).")
    parser.add_argument("--budget", type=float, default=90.0, help="Latency budget in seconds (default: 90).")
    parser.add_argument(
        "--style",
        choices=["auto", "kr-legal", "section", "exact"],
        default="auto",
        help="Citation parsing style (default: auto).",
    )
    parser.add_argument("--aliases", help="Path to JSON mapping of document aliases to canonical names.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rubric",
        description="Citation-grounded RAG evaluation, numeric auditing, tail-latency diagnostics, and A/B diffing.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_score = sub.add_parser("score", help="Score a single evaluation report (JSON or JSONL).")
    p_score.add_argument("input", help="Path to evaluation JSON/JSONL file.")
    p_score.add_argument("--format", choices=["md", "json", "html"], default="md")
    p_score.add_argument("--out", help="Write report to file instead of stdout.")
    p_score.add_argument("--title", help="Custom report title.")
    p_score.add_argument("--allow-doc", help="Comma-separated allowlist of document names for leak detection.")
    p_score.add_argument("--compact", action="store_true", help="Omit per-row results in JSON output.")
    p_score.add_argument("--min-recall", type=float, help="Fail (exit 1) if recall %% drops below threshold.")
    p_score.add_argument("--min-trap", type=float, help="Fail (exit 1) if trap defense %% drops below threshold.")
    p_score.add_argument("--max-leaks", type=int, help="Fail (exit 1) if out-of-scope leaks exceed threshold.")
    _add_scoring_args(p_score)
    p_score.set_defaults(func=_cmd_score)

    p_diff = sub.add_parser("diff", help="Compare two evaluation runs (A/B regression report).")
    p_diff.add_argument("baseline", help="Baseline evaluation JSON/JSONL.")
    p_diff.add_argument("candidate", help="Candidate evaluation JSON/JSONL.")
    p_diff.add_argument("--label-a", help="Display name for baseline run.")
    p_diff.add_argument("--label-b", help="Display name for candidate run.")
    p_diff.add_argument("--title", help="Custom HTML report title.")
    p_diff.add_argument("--format", choices=["md", "json", "html", "pr"], default="md")
    p_diff.add_argument("--out", help="Write diff report to file instead of stdout.")
    p_diff.add_argument("--fail-on-regression", action="store_true", help="Fail (exit 1) if any shared ID regresses.")
    p_diff.add_argument("--max-regressions", type=int, help="Max allowed regressed IDs before exit 1.")
    p_diff.add_argument("--min-recall-delta", type=float, help="Min allowed recall delta in percentage points (e.g. -1.0).")
    p_diff.add_argument("--min-trap-delta", type=float, help="Min allowed trap defense delta in percentage points.")
    p_diff.add_argument("--max-p95-delta", type=float, help="Max allowed p95 latency increase in seconds (e.g. 2.0).")
    _add_scoring_args(p_diff)
    p_diff.set_defaults(func=_cmd_diff)

    p_diag = sub.add_parser("diagnose", help="Surface failure modes, worst slices, soft-refusal misses, and outliers.")
    p_diag.add_argument("input", help="Path to evaluation JSON/JSONL file.")
    p_diag.add_argument("--format", choices=["md", "json"], default="md")
    p_diag.add_argument("--out", help="Write diagnostic report to file instead of stdout.")
    p_diag.add_argument("--title", help="Custom report title.")
    p_diag.add_argument("--allow-doc", help="Comma-separated allowlist of document names for leak detection.")
    p_diag.add_argument("--limit", type=int, default=10, help="Max items per failure category (default: 10).")
    _add_scoring_args(p_diag)
    p_diag.set_defaults(func=_cmd_diagnose)

    p_math = sub.add_parser("audit-math", help="Audit inline arithmetic expressions inside model answers.")
    p_math.add_argument("input", help="Path to evaluation JSON/JSONL file.")
    p_math.add_argument("--format", choices=["md", "json"], default="md")
    p_math.add_argument("--out", help="Write audit report to file instead of stdout.")
    p_math.add_argument("--limit", type=int, default=25, help="Max flagged items in Markdown output.")
    p_math.set_defaults(func=_cmd_audit_math)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
