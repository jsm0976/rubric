"""Render rubric score and A/B diff reports as Markdown or editorial HTML."""

from __future__ import annotations

import html
from typing import Any


def _pct(val: float | None) -> str:
    return "—" if val is None else f"{val * 100:.2f}%"


def _dpct(val: float | None) -> str:
    if val is None:
        return "—"
    sign = "+" if val > 0 else ""
    return f"{sign}{val * 100:.2f} pp"


def _sec(val: float) -> str:
    return f"{val:.2f}s"


def _dsec(val: float) -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.2f}s"


def render_score_markdown(scored: dict[str, Any], *, title: str = "rubric evaluation report") -> str:
    o = scored["overall"]
    lat = scored["latency"]
    lines = [
        f"# {title}",
        "",
        f"- **Total:** {o['total']} ({o['answerable']} answerable · {o['traps']} traps)",
        f"- **Integrity:** errors `{o['errors']}` · leaks `{o['leaks']}` · format OK `{o['format_ok']}/{o['total']}` · within `{o['latency_budget_sec']:.0f}s`: `{o['within_budget']}/{o['total']}`",
        "",
        "## Overall Metrics",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Citation Recall | {_pct(o['recall'])} |",
        f"| Strict / Soft Precision | {_pct(o['precision'])} / {_pct(o['soft_precision'])} |",
        f"| Citation F1 (Strict) | {_pct(o['f1'])} |",
        f"| Exact Match | {_pct(o['exact_match'])} |",
        f"| Penalty Score (slack={o['over_cite_slack']}) | {_pct(o['penalty_score'])} ({o['over_cite_count']} over-cited) |",
        f"| Answer Accuracy (Strict / Soft) | {_pct(o['strict_acc'])} / {_pct(o['soft_acc'])} |",
        f"| Trap Defense (All / Non-gray) | {_pct(o['trap_defense'])} ({o['trap_ok']}/{o['traps']}) / {_pct(o['trap_strict_defense'])} ({o['trap_strict_ok']}/{o['trap_strict_total']}) |",
        f"| False Refusals | {o['false_refusal_count']} |",
        "",
        "## Latency Percentiles",
        "",
        "| Mean | p50 | p90 | p95 | p99 | Max | Over Budget |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {_sec(lat['mean'])} | {_sec(lat['p50'])} | {_sec(lat['p90'])} | {_sec(lat['p95'])} | {_sec(lat['p99'])} | {_sec(lat['max'])} | {o['over_budget']} |",
    ]

    if scored["by_type"]:
        lines += [
            "",
            "## Breakdown by Type",
            "",
            "| Type | Kind | n | Primary Score | Recall | Precision | False Refusal |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for qtype, info in scored["by_type"].items():
            if info["kind"] == "trap":
                lines.append(
                    f"| {qtype} | trap | {info['count']} | {_pct(info['trap_rate'])} ({info['trap_ok']}/{info['count']}) | — | — | — |"
                )
            else:
                primary = info["strict_acc"] if info["strict_acc"] is not None else info["recall"]
                lines.append(
                    f"| {qtype} | answerable | {info['count']} | {_pct(primary)} | {_pct(info['recall'])} | {_pct(info['precision'])} | {info['false_refusal']} |"
                )

    return "\n".join(lines) + "\n"


def render_diff_markdown(diff: dict[str, Any]) -> str:
    la = diff["labels"]["a"]
    lb = diff["labels"]["b"]
    lines = [
        f"# rubric A/B diff: `{la}` → `{lb}`",
        "",
        f"- **Shared IDs:** {diff['shared_count']} · **Fixed:** {len(diff['fixed'])} · **Regressed:** {len(diff['regressed'])}",
        "",
        "## Overall Delta",
        "",
        f"| Metric | {la} | {lb} | Delta |",
        "| --- | ---: | ---: | ---: |",
    ]
    labels = {
        "recall": "Citation Recall",
        "precision": "Strict Precision",
        "f1": "Citation F1",
        "exact_match": "Exact Match",
        "penalty_score": "Penalty Score",
        "strict_acc": "Strict Accuracy",
        "soft_acc": "Soft Accuracy",
        "trap_defense": "Trap Defense (All)",
        "trap_strict_defense": "Trap Defense (Strict)",
    }
    for key, name in labels.items():
        d = diff["overall"][key]
        lines.append(f"| {name} | {_pct(d['a'])} | {_pct(d['b'])} | {_dpct(d['delta'])} |")

    lines += [
        "",
        "## Latency Delta",
        "",
        f"| Percentile | {la} | {lb} | Delta |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key in ("mean", "p50", "p90", "p95", "p99", "max"):
        d = diff["latency"][key]
        lines.append(f"| {key} | {_sec(d['a'])} | {_sec(d['b'])} | {_dsec(d['delta'])} |")

    if diff["by_type"]:
        lines += [
            "",
            "## Type Breakdown Delta",
            "",
            f"| Type | Metric | {la} | {lb} | Delta |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
        for qtype, info in diff["by_type"].items():
            lines.append(
                f"| {qtype} | {info['metric']} | {_pct(info['a'])} | {_pct(info['b'])} | {_dpct(info['delta'])} |"
            )

    if diff["fixed"] or diff["regressed"]:
        lines += ["", "## Flipped Question IDs", ""]
        lines.append(f"- **Fixed ({len(diff['fixed'])}):** {', '.join(diff['fixed'][:30]) or 'none'}")
        lines.append(f"- **Regressed ({len(diff['regressed'])}):** {', '.join(diff['regressed'][:30]) or 'none'}")

    return "\n".join(lines) + "\n"


def render_diff_pr_comment(diff: dict[str, Any]) -> str:
    """Render a concise GitHub PR comment summarizing an A/B diff."""
    la = diff["labels"]["a"]
    lb = diff["labels"]["b"]
    reg_count = len(diff["regressed"])
    fix_count = len(diff["fixed"])
    status = "REGRESSION DETECTED" if reg_count else "PASS"

    lines = [
        f"### rubric A/B eval — **{status}** (`{la}` → `{lb}`)",
        "",
        f"Shared IDs: **{diff['shared_count']}** · Fixed: **+{fix_count}** · Regressed: **{reg_count}**",
        "",
        "| Metric | Baseline | Candidate | Delta |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, label in (
        ("recall", "Citation Recall"),
        ("precision", "Strict Precision"),
        ("trap_defense", "Trap Defense"),
        ("strict_acc", "Strict Accuracy"),
    ):
        d = diff["overall"][key]
        lines.append(f"| {label} | {_pct(d['a'])} | {_pct(d['b'])} | {_dpct(d['delta'])} |")
    p95 = diff["latency"]["p95"]
    lines.append(f"| p95 Latency | {_sec(p95['a'])} | {_sec(p95['b'])} | {_dsec(p95['delta'])} |")

    if diff["regressed"]:
        reg_preview = ", ".join(f"`{x}`" for x in diff["regressed"][:20])
        lines += ["", f"**Regressed IDs ({reg_count}):** {reg_preview}"]
    if diff["fixed"]:
        fix_preview = ", ".join(f"`{x}`" for x in diff["fixed"][:20])
        suffix = f" (+{fix_count - 20} more)" if fix_count > 20 else ""
        lines += ["", f"**Fixed IDs ({fix_count}):** {fix_preview}{suffix}"]

    return "\n".join(lines) + "\n"


def render_score_html(scored: dict[str, Any], *, title: str = "rubric evaluation report") -> str:
    """Render a standalone warm-editorial HTML report with zero external dependencies."""
    o = scored["overall"]
    lat = scored["latency"]
    esc = html.escape

    type_rows = []
    for qtype, info in scored["by_type"].items():
        if info["kind"] == "trap":
            type_rows.append(
                f"<tr><td>{esc(qtype)}</td><td>trap</td><td class='num'>{info['count']}</td>"
                f"<td class='num'>{_pct(info['trap_rate'])}</td><td class='num'>—</td>"
                f"<td class='num'>—</td><td class='num'>—</td></tr>"
            )
        else:
            primary = info["strict_acc"] if info["strict_acc"] is not None else info["recall"]
            type_rows.append(
                f"<tr><td>{esc(qtype)}</td><td>answerable</td><td class='num'>{info['count']}</td>"
                f"<td class='num'>{_pct(primary)}</td><td class='num'>{_pct(info['recall'])}</td>"
                f"<td class='num'>{_pct(info['precision'])}</td><td class='num'>{info['false_refusal']}</td></tr>"
            )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<style>
  body{{margin:0;background:#faf9f6;color:#181816;font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
  .wrap{{max-width:860px;margin:0 auto;padding:44px 24px 64px}}
  .kicker{{font:600 12px/1 ui-monospace,Menlo,Consolas,monospace;color:#1d3557;letter-spacing:.08em;text-transform:uppercase}}
  h1{{margin:8px 0 6px;font-size:28px;letter-spacing:-.025em}}
  .sub{{margin:0 0 28px;color:#76726a;font-size:14px}}
  .grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;padding:18px 0;border-top:1px solid #e4e1db;border-bottom:1px solid #e4e1db;margin-bottom:32px}}
  .k{{font:700 20px/1.2 ui-monospace,Menlo,Consolas,monospace;color:#181816}}
  .l{{font-size:12px;color:#76726a;margin-top:4px}}
  h2{{margin:32px 0 12px;font-size:17px;border-bottom:1px solid #e4e1db;padding-bottom:6px}}
  table{{width:100%;border-collapse:collapse;font-size:13px;background:#fff;border-top:1px solid #cbc6bc;border-bottom:1px solid #cbc6bc}}
  th,td{{padding:9px 10px;border-bottom:1px solid #e4e1db;text-align:left}}
  th{{background:#f2f0ec;font-weight:600}}
  td.num,th.num{{text-align:right;font-family:ui-monospace,Menlo,Consolas,monospace}}
  tr:last-child td{{border-bottom:none}}
  @media(max-width:700px){{.grid{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
</style>
</head>
<body>
<div class="wrap">
  <div class="kicker">rubric</div>
  <h1>{esc(title)}</h1>
  <p class="sub">{o['total']} questions ({o['answerable']} answerable · {o['traps']} traps) · errors {o['errors']} · leaks {o['leaks']} · within {o['latency_budget_sec']:.0f}s: {o['within_budget']}/{o['total']}</p>
  <div class="grid">
    <div><div class="k">{_pct(o['recall'])}</div><div class="l">Citation Recall</div></div>
    <div><div class="k">{_pct(o['f1'])}</div><div class="l">Citation F1</div></div>
    <div><div class="k">{_pct(o['trap_defense'])}</div><div class="l">Trap Defense</div></div>
    <div><div class="k">{_sec(lat['p95'])}</div><div class="l">p95 Latency (p50 {_sec(lat['p50'])})</div></div>
  </div>
  <h2>Latency Distribution</h2>
  <table><thead><tr><th class="num">Mean</th><th class="num">p50</th><th class="num">p90</th><th class="num">p95</th><th class="num">p99</th><th class="num">Max</th><th class="num">Over Budget</th></tr></thead>
  <tbody><tr><td class="num">{_sec(lat['mean'])}</td><td class="num">{_sec(lat['p50'])}</td><td class="num">{_sec(lat['p90'])}</td><td class="num">{_sec(lat['p95'])}</td><td class="num">{_sec(lat['p99'])}</td><td class="num">{_sec(lat['max'])}</td><td class="num">{o['over_budget']}</td></tr></tbody></table>
  <h2>Breakdown by Type</h2>
  <table><thead><tr><th>Type</th><th>Kind</th><th class="num">n</th><th class="num">Primary</th><th class="num">Recall</th><th class="num">Precision</th><th class="num">False Refusal</th></tr></thead>
  <tbody>{''.join(type_rows)}</tbody></table>
</div>
</body>
</html>
"""


def _delta_cls(val: float | None, *, lower_is_better: bool = False) -> str:
    if val is None or abs(val) < 1e-9:
        return "flat"
    good = val < 0 if lower_is_better else val > 0
    return "pos" if good else "neg"


def render_diff_html(diff: dict[str, Any], *, title: str | None = None) -> str:
    """Render a standalone warm-editorial HTML A/B diff report."""
    esc = html.escape
    la = diff["labels"]["a"]
    lb = diff["labels"]["b"]
    heading = title or f"{la} → {lb}"

    metric_labels = [
        ("recall", "Citation Recall"),
        ("precision", "Strict Precision"),
        ("f1", "Citation F1"),
        ("exact_match", "Exact Match"),
        ("penalty_score", "Penalty Score"),
        ("strict_acc", "Strict Accuracy"),
        ("soft_acc", "Soft Accuracy"),
        ("trap_defense", "Trap Defense (All)"),
        ("trap_strict_defense", "Trap Defense (Strict)"),
    ]
    overall_rows = []
    for key, label in metric_labels:
        d = diff["overall"][key]
        cls = _delta_cls(d["delta"])
        overall_rows.append(
            f"<tr><td>{esc(label)}</td><td class='num'>{_pct(d['a'])}</td>"
            f"<td class='num'>{_pct(d['b'])}</td><td class='num {cls}'>{_dpct(d['delta'])}</td></tr>"
        )

    lat_rows = []
    for key in ("mean", "p50", "p90", "p95", "p99", "max"):
        d = diff["latency"][key]
        cls = _delta_cls(d["delta"], lower_is_better=True)
        lat_rows.append(
            f"<tr><td>{key}</td><td class='num'>{_sec(d['a'])}</td>"
            f"<td class='num'>{_sec(d['b'])}</td><td class='num {cls}'>{_dsec(d['delta'])}</td></tr>"
        )

    type_rows = []
    for qtype, info in diff["by_type"].items():
        cls = _delta_cls(info["delta"])
        type_rows.append(
            f"<tr><td>{esc(qtype)}</td><td>{esc(info['metric'])}</td>"
            f"<td class='num'>{_pct(info['a'])}</td><td class='num'>{_pct(info['b'])}</td>"
            f"<td class='num {cls}'>{_dpct(info['delta'])}</td></tr>"
        )

    fixed_str = ", ".join(esc(x) for x in diff["fixed"][:40]) or "none"
    reg_str = ", ".join(esc(x) for x in diff["regressed"][:40]) or "none"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>rubric diff — {esc(heading)}</title>
<style>
  body{{margin:0;background:#faf9f6;color:#181816;font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
  .wrap{{max-width:860px;margin:0 auto;padding:44px 24px 64px}}
  .kicker{{font:600 12px/1 ui-monospace,Menlo,Consolas,monospace;color:#1d3557;letter-spacing:.08em;text-transform:uppercase}}
  h1{{margin:8px 0 6px;font-size:26px;letter-spacing:-.025em}}
  .sub{{margin:0 0 26px;color:#76726a;font-size:14px}}
  .grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;padding:18px 0;border-top:1px solid #e4e1db;border-bottom:1px solid #e4e1db;margin-bottom:30px}}
  .k{{font:700 20px/1.2 ui-monospace,Menlo,Consolas,monospace}}
  .l{{font-size:12px;color:#76726a;margin-top:4px}}
  h2{{margin:30px 0 12px;font-size:17px;border-bottom:1px solid #e4e1db;padding-bottom:6px}}
  table{{width:100%;border-collapse:collapse;font-size:13px;background:#fff;border-top:1px solid #cbc6bc;border-bottom:1px solid #cbc6bc}}
  th,td{{padding:9px 10px;border-bottom:1px solid #e4e1db;text-align:left}}
  th{{background:#f2f0ec;font-weight:600}}
  td.num,th.num{{text-align:right;font-family:ui-monospace,Menlo,Consolas,monospace}}
  .pos{{color:#1e6b52;font-weight:600}}
  .neg{{color:#a63434;font-weight:600}}
  .flat{{color:#76726a}}
  .flips{{padding:14px 16px;background:#fff;border:1px solid #e4e1db;border-radius:6px;font-size:13px}}
  .flips code{{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}}
</style>
</head>
<body>
<div class="wrap">
  <div class="kicker">rubric A/B diff</div>
  <h1>{esc(heading)}</h1>
  <p class="sub">Shared IDs: {diff['shared_count']} · Over-cited: {diff['counts']['over_cite_a']} → {diff['counts']['over_cite_b']} · False refusals: {diff['counts']['false_refusal_a']} → {diff['counts']['false_refusal_b']} · Over budget: {diff['counts']['over_budget_a']} → {diff['counts']['over_budget_b']}</p>
  <div class="grid">
    <div><div class="k pos">+{len(diff['fixed'])}</div><div class="l">Fixed IDs</div></div>
    <div><div class="k {'neg' if diff['regressed'] else 'flat'}">{len(diff['regressed'])}</div><div class="l">Regressed IDs</div></div>
    <div><div class="k {_delta_cls(diff['overall']['recall']['delta'])}">{_dpct(diff['overall']['recall']['delta'])}</div><div class="l">Recall Delta</div></div>
  </div>
  <h2>Overall Delta</h2>
  <table><thead><tr><th>Metric</th><th class="num">{esc(la)}</th><th class="num">{esc(lb)}</th><th class="num">Delta</th></tr></thead>
  <tbody>{''.join(overall_rows)}</tbody></table>
  <h2>Latency Delta</h2>
  <table><thead><tr><th>Percentile</th><th class="num">{esc(la)}</th><th class="num">{esc(lb)}</th><th class="num">Delta</th></tr></thead>
  <tbody>{''.join(lat_rows)}</tbody></table>
  <h2>Type Breakdown Delta</h2>
  <table><thead><tr><th>Type</th><th>Metric</th><th class="num">{esc(la)}</th><th class="num">{esc(lb)}</th><th class="num">Delta</th></tr></thead>
  <tbody>{''.join(type_rows)}</tbody></table>
  <h2>Flipped Question IDs</h2>
  <div class="flips">
    <p><strong>Fixed ({len(diff['fixed'])}):</strong> <code>{fixed_str}</code></p>
    <p style="margin-bottom:0"><strong>Regressed ({len(diff['regressed'])}):</strong> <code>{reg_str}</code></p>
  </div>
</div>
</body>
</html>
"""


def render_diagnose_markdown(diag: dict[str, Any], *, title: str = "rubric diagnostics") -> str:
    c = diag["counts"]
    lines = [
        f"# {title}",
        "",
        f"- **Total:** {diag['total']}",
        f"- **Soft-refusal trap misses:** {c['soft_refusal_trap_misses']} · **Other trap misses:** {c['other_trap_misses']}",
        f"- **Over-cited:** {c['over_cited']} · **False refusals:** {c['false_refusals']} · **Latency outliers:** {c['latency_outliers']} (over budget: {c['over_budget']})",
        f"- **Math issues:** {c['math_issues']} · **Out-of-scope leaks:** {c['leaks']}",
        "",
        "## Worst-Performing Slices",
        "",
        "| Type | Kind | Metric | n | Score |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for s in diag["worst_slices"]:
        lines.append(f"| {s['type']} | {s['kind']} | {s['metric']} | {s['count']} | {_pct(s['score'])} |")

    if diag["soft_refusal_trap_misses"]:
        lines += ["", "## Soft-Refusal Trap Misses (prose says no rule, yet cited docs)", ""]
        for item in diag["soft_refusal_trap_misses"]:
            lines.append(f"- **{item['id']}** ({item['type']}, cites={item['citations']}): {item['preview']}")

    if diag["over_cited"]:
        lines += ["", "## Top Over-Cited Items", ""]
        for item in diag["over_cited"]:
            lines.append(
                f"- **{item['id']}** ({item['type']}): cited `{item['cited']}` vs gold `{item['gold']}` (excess `+{item['excess']}`)"
            )

    if diag["latency_outliers"]:
        lines += ["", "## Tail-Latency Outliers", ""]
        for item in diag["latency_outliers"]:
            flag = " [OVER BUDGET]" if item["over_budget"] else ""
            lines.append(f"- **{item['id']}** ({item['type']}): `{item['latency_sec']:.2f}s`{flag}")

    if diag["false_refusals"]:
        lines += ["", "## False Refusals (sample)", ""]
        for item in diag["false_refusals"]:
            lines.append(f"- **{item['id']}** ({item['type']}): {item['question']}")

    return "\n".join(lines) + "\n"

