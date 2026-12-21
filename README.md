# rubric

[![PyPI](https://img.shields.io/pypi/v/rubric-rag.svg)](https://pypi.org/project/rubric-rag/)
[![CI](https://github.com/jsm0976/rubric/actions/workflows/ci.yml/badge.svg)](https://github.com/jsm0976/rubric/actions/workflows/ci.yml)
[![Python](https://img.shields.io/pypi/pyversions/rubric-rag.svg)](https://pypi.org/project/rubric-rag/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

> Zero-dependency Python toolkit for **citation-grounded RAG evaluation**, **arithmetic auditing**, **tail-latency diagnostics**, and **A/B regression diffing**.

Named after the red-ink headings in medieval manuscripts — and their modern meaning as an explicit scoring standard — `rubric` extracts the deterministic evaluation machinery originally built for [Fact Law](https://github.com/hwcho1120/AI-Q-A) (2nd Place, 2026 AI-Roundup) into a clean, API-free package that works with any RAG output file (`JSON` / `JSONL`).

---

## Why `rubric`?

Average scores hide the bugs that break high-stakes RAG systems:

- **Soft vs. strict citation precision:** Article-level partial credit can mask paragraph-level mismatches by nearly 9 percentage points. `rubric` reports **both** `strict_precision` and `soft_precision`, plus over-citation penalties (`len(gold) + slack`).
- **Tail latency:** A `5.05s` median can coexist with a `53.24s` mean when 2% of requests stall past the timeout budget. `rubric` always reports `mean / p50 / p90 / p95 / p99 / max`.
- **Rule-colliding trap sets:** Separates `trap_defense` (all unanswerable items) from `trap_strict_defense` (excluding gray-zone delegation items whose labels collide with scoring rules).
- **Safe arithmetic auditing:** Evaluates inline equations in prose answers without `eval()`, masks Korean date expressions (`6월 1일 + 7일 = 6월 8일`), handles `%` multipliers (`500대 × 40% = 200대`), and respects fraction literals (`100/1,000 ÷ 25/1,000 = 4배`).

---

## Installation

Pure Python stdlib (`>= 3.11`), zero runtime dependencies.

```bash
pip install rubric-rag
```

Or from source:

```bash
git clone https://github.com/jsm0976/rubric.git
cd rubric
pip install -e .
```

---

## Quickstart

### 1. Score a run (`md`, `json`, or standalone `html`)

```bash
rubric score examples/sample_run_a.json
rubric score examples/sample_run_a.json --format html --out out/report.html
rubric score run.jsonl --slack 2 --budget 90 --allow-doc "Doc A,Doc B"
```

### 2. Run an A/B regression diff (`md`, `json`, or standalone `html`)

```bash
rubric diff examples/sample_run_a.json examples/sample_run_b.json --label-a baseline --label-b v2
rubric diff examples/sample_run_a.json examples/sample_run_b.json --format html --out out/diff.html
```

Outputs overall deltas, latency percentile deltas, per-type shifts, and exact **fixed / regressed question IDs** on the included **80-question synthetic benchmark** (zero competition data):

```text
Shared IDs: 80 · Fixed: 20 · Regressed: 2 (S011, S048)
Citation Recall:   87.11% -> 97.66% (+10.55 pp)
Strict Precision:  71.72% -> 90.86% (+19.14 pp)
Strict Accuracy:   70.31% -> 93.75% (+23.44 pp)
Trap Defense:      75.00% -> 93.75% (+18.75 pp)
p95 Latency:       16.04s ->  7.67s (-8.37s)
```

### 3. Diagnose failure modes & worst slices

```bash
rubric diagnose examples/sample_run_a.json
```

Surfaces **worst-performing slices**, **soft-refusal trap misses** (prose says *"no rule / 규정이 없습니다"* yet still cites documents), **over-cited items**, **false refusals**, **tail-latency outliers**, **math issues**, and **out-of-scope leaks**.

### 4. Pluggable citation styles & document aliases (`--style`, `--aliases`)

Works beyond Korean statutes — supports academic/technical anchors out of the box (`paper.pdf#p12`, `docs/guide.md §3.2`, `RFC 9110 §9.3`), plus alias normalization for inconsistent doc names:

```bash
rubric score run.jsonl --style section --aliases aliases.json
rubric score run.jsonl --style exact
```

```json
{
  "rfc9110": "RFC 9110",
  "서울시 주차장 조례": "서울특별시 주차장 설치 및 관리 조례"
}
```

### 5. CI regression gates & PR comment format (GitHub Actions)

Both `score` and `diff` can exit with code `1` when quality or latency thresholds fail, and `diff --format pr` renders a compact comment ready for `gh pr comment`:

```bash
# Block PRs if any question regresses, recall drops > 1 pp, or p95 rises > 2s
rubric diff examples/sample_run_a.json examples/sample_run_b.json \
  --fail-on-regression \
  --min-recall-delta -1.0 \
  --min-trap-delta 0 \
  --max-p95-delta 2.0
# -> [GATE FAIL] regressed IDs 2 > max allowed 0 (exit code 1)

# Generate a compact GitHub PR comment
rubric diff examples/sample_run_a.json examples/sample_run_b.json --format pr --out pr_comment.md

# Enforce single-run quality floor
rubric score examples/sample_run_b.json --min-recall 95 --min-trap 90 --max-leaks 0
```

### 6. Audit inline arithmetic in answers

```bash
rubric audit-math examples/sample_run_a.json
```

```text
- Checked: 80 answers · Flagged: 2
- S013 (시나리오-단답계산): `3,000×2+1,000×2` stated `10000.0` (expected `8000.0`)
- S014 (시나리오-단답계산): `500×4+200×3` stated `2900.0` (expected `2600.0`)
```

---

## Python API

```python
from rubric import load_aliases, load_records, score_run, diff_runs, check_arithmetic, is_derivable

baseline = score_run(load_records("examples/sample_run_a.json"))
candidate = score_run(
    load_records("examples/sample_run_b.json"),
    aliases=load_aliases("aliases.json"),  # optional doc normalization
    judge_fn=None,  # optional callable(EvalRecord) -> "CORRECT" | "PARTIAL" | "WRONG" | 1.0/0.5/0.0
)
report = diff_runs(baseline, candidate, label_a="baseline", label_b="v2")

issues, _ = check_arithmetic("3,000 × 2 + 1,000 × 2 = 10,000원")
grounded = is_derivable(12000, source_values=[3000, 2000, 1000], question_values=[2])
```

---

## Input Schema

Accepts a JSON list, an object with a `rows` array (compatible with `Fact Law` benchmark reports), or JSONL:

```json
{
  "id": "S001",
  "type": "scenario-conditional",
  "question": "...",
  "gold": [["Document A 제8조 제1항"]],
  "answer": "...",
  "citations": ["Document A 제8조 제1항"],
  "verdict": "CORRECT",
  "sec": 5.1
}
```

- Set `"gold": []` for unanswerable / trap items.
- Each inner list in `gold` represents one required slot containing acceptable alternatives.
- `verdict` (`CORRECT` / `PARTIAL` / `WRONG` or `1.0` / `0.5` / `0.0`) is optional; citation metrics work fully without an LLM judge.

---

## Validation on Real Benchmark Reports (2,500 questions)

Tested locally against the three private evaluation reports from `Fact Law` (raw competition datasets are **not** included in this repository):

| Report | n | Recall | Strict Precision | Soft Precision | EM | Over-cited | Trap (All / Strict) | p50 | p95 | p99 | Math Flags |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TestSet 1 | 1,000 | 97.05% | 67.88% | 76.61% | 45.62% | 96 | 96.50% / 97.73% | 5.21s | 10.84s | 27.78s | 0 |
| TestSet 2 | 1,000 | 96.22% | 69.99% | 78.10% | 51.12% | 112 | 97.00% / 97.33% | 5.52s | 12.85s | 29.06s | 0 |
| TestSet 3 (pre-V2.4) | 500 | 92.65% | 68.99% | 76.23% | 49.50% | 54 | 88.00% / 92.00% | 5.05s | 20.43s | 4,070.47s | 0 |

Running `rubric` across those 2,500 real outputs immediately uncovered four concrete findings:
1. An **~8.7 pp gap** between paragraph-exact `strict_precision` (`67.88%`) and article-level `soft_precision` (`76.61%`) that had been merged under a single precision column.
2. **4 of 6 `근거없음-가상규정` failures** on TestSet 3 were *soft-refusal misses* (the prose correctly stated there was no rule, yet still attached 2–6 citations instead of refusing cleanly).
3. The TestSet 3 tail-latency spike came from **consecutive IDs (`W0307..W0311`, ~4,071s)** — pointing to a single API/network stall burst rather than intrinsically slow questions.
4. Three prose-math edge cases (`%` multipliers and fraction division `100/1,000 ÷ 25/1,000 = 4`), now fixed and locked in by unit tests.

---

## Development

```bash
python -m unittest discover -s tests -v
```

```text
src/rubric/
  citations.py   # Multi-style citation parsing (kr-legal / section / exact), penalties
  metrics.py     # Overall metrics, latency percentiles, per-type breakdown
  numeric.py     # Safe recursive-descent arithmetic checker & derivability check
  diagnose.py    # Worst slices, soft-refusal misses, over-cited items, tail outliers
  loader.py      # JSON / JSONL / report.rows loader
  diff.py        # A/B comparison & flipped question IDs
  report.py      # Markdown & standalone HTML renderers (score + diff)
  cli.py         # `rubric score | diff | diagnose | audit-math`
```

---

## License

MIT © 2026 Seongmin Jang ([@jsm0976](https://github.com/jsm0976))
