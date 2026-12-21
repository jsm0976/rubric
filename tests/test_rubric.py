from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rubric import check_arithmetic, diagnose_run, diff_runs, is_derivable, load_aliases, load_records, render_diff_pr_comment, score_run
from rubric.citations import match_score, parse_citation, score_citations
from rubric.cli import main as cli_main
from rubric.loader import EvalRecord
from rubric.report import render_diagnose_markdown, render_diff_html, render_diff_markdown, render_score_html, render_score_markdown


class CitationTests(unittest.TestCase):
    def test_parse_korean_article_and_annex(self) -> None:
        c = parse_citation("서울특별시 금연환경 조성 및 간접흡연 피해방지조례 제6조 제2항")
        self.assertEqual(c.article, "6")
        self.assertEqual(c.paragraph, "2")
        self.assertFalse(c.is_annex)

        c_sub = parse_citation("서울특별시 동물보호 조례 제7조의4 제1항")
        self.assertEqual(c_sub.article, "7의4")
        self.assertEqual(c_sub.paragraph, "1")

        c_annex = parse_citation("서울특별시 도시공원 조례 별표 3")
        self.assertTrue(c_annex.is_annex)
        self.assertEqual(c_annex.article, "별표3")

    def test_match_score_exact_partial_miss(self) -> None:
        gold = "서울특별시 주차장 설치 및 관리 조례 제8조 제1항"
        self.assertEqual(match_score(gold, gold), 1.0)
        self.assertEqual(match_score("서울특별시 주차장 설치 및 관리 조례 제8조 제2항", gold), 0.5)
        self.assertEqual(match_score("서울특별시 도시공원 조례 제8조 제1항", gold), 0.0)

    def test_section_and_exact_styles(self) -> None:
        self.assertEqual(match_score("paper.pdf#p12", "paper.pdf#p12"), 1.0)
        self.assertEqual(match_score("paper.pdf#p12", "paper.pdf#p14"), 0.5)
        self.assertEqual(match_score("paper.pdf#p12", "other.pdf#p12"), 0.0)
        self.assertEqual(match_score("docs/guide.md §3.2", "docs/guide.md §3.2"), 1.0)
        self.assertEqual(match_score("docs/guide.md §3.2", "docs/guide.md §4.1"), 0.5)
        self.assertEqual(match_score("paper.pdf#p12", "paper.pdf#p14", style="exact"), 0.0)

    def test_aliases_normalization_and_loader(self) -> None:
        aliases = {"rfc9110": "RFC 9110", "서울시 주차장 조례": "서울특별시 주차장 설치 및 관리 조례"}
        self.assertEqual(match_score("rfc9110#9.3", "RFC 9110 §9.3", aliases=aliases), 1.0)
        self.assertEqual(
            match_score(
                "서울시 주차장 조례 제8조 제1항",
                "서울특별시 주차장 설치 및 관리 조례 제8조 제1항",
                aliases=aliases,
            ),
            1.0,
        )
        with tempfile.TemporaryDirectory() as td:
            ap = Path(td) / "aliases.json"
            ap.write_text(json.dumps(aliases, ensure_ascii=False), encoding="utf-8")
            loaded = load_aliases(ap)
            self.assertEqual(match_score("rfc9110#9.3", "RFC 9110 §9.3", aliases=loaded), 1.0)
            jp = Path(td) / "run.jsonl"
            jp.write_text(
                json.dumps(
                    {
                        "id": "A1",
                        "type": "tech",
                        "gold": [["RFC 9110 §9.3"]],
                        "answer": "GET is safe.",
                        "citations": ["rfc9110#9.3"],
                        "sec": 1.2,
                    },
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            out_json = Path(td) / "scored.json"
            rc = cli_main(["score", str(jp), "--aliases", str(ap), "--format", "json", "--out", str(out_json)])
            self.assertEqual(rc, 0)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["overall"]["recall"], 1.0)
            self.assertEqual(data["overall"]["exact_match"], 1.0)

    def test_over_citation_penalty_and_leak(self) -> None:
        res = score_citations(
            [
                "서울특별시 조례 제1조 제1항",
                "서울특별시 조례 제1조 제2항",
                "서울특별시 조례 제1조 제3항",
                "강남구 조례 제1조 제1항",
            ],
            [["서울특별시 조례 제1조 제1항"]],
            over_cite_slack=2,
            allowed_docs=["서울특별시 조례"],
        )
        self.assertEqual(res["recall"], 1.0)
        self.assertEqual(res["precision"], 0.25)
        self.assertEqual(res["soft_precision"], 0.5)
        self.assertTrue(res["over_cite"])
        self.assertAlmostEqual(res["penalty_score"], 0.75)
        self.assertTrue(res["leak"])


class NumericTests(unittest.TestCase):
    def test_date_masking_prevents_false_positive(self) -> None:
        issues, _ = check_arithmetic("공고 기간은 6월 1일 + 7일 = 6월 8일입니다.")
        self.assertEqual(issues, [])

    def test_percent_and_fraction_division_prose(self) -> None:
        issues1, _ = check_arithmetic("500대 × 40% = 200대가 됩니다.")
        self.assertEqual(issues1, [])
        issues2, _ = check_arithmetic("800대 × 1.5% = 12대로 산출됩니다.")
        self.assertEqual(issues2, [])
        issues3, _ = check_arithmetic("100/1,000 ÷ 25/1,000 = 4배입니다.")
        self.assertEqual(issues3, [])

    def test_catches_real_arithmetic_error(self) -> None:
        issues, _ = check_arithmetic("어른 2명, 어린이 2명: 3,000 × 2 + 1,000 × 2 = 10,000원")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].expected, 8000.0)
        self.assertEqual(issues[0].stated, 10000.0)

    def test_correct_arithmetic_passes(self) -> None:
        issues, verified = check_arithmetic("3,000 * 2 + 2,000 * 2 + 1,000 * 2 = 12,000원")
        self.assertEqual(issues, [])
        self.assertIn(12000.0, verified)

    def test_derivable_values(self) -> None:
        self.assertTrue(is_derivable(12000, [3000, 2000, 1000], [2]))
        self.assertTrue(is_derivable(6, [10]))  # majority: 10 // 2 + 1 = 6
        self.assertFalse(is_derivable(987654, [3000, 1000], [2]))


class MetricsDiffReportTests(unittest.TestCase):
    def test_score_and_diff_sample_runs(self) -> None:
        rec_a = load_records(ROOT / "examples" / "sample_run_a.json")
        rec_b = load_records(ROOT / "examples" / "sample_run_b.json")
        sa = score_run(rec_a)
        sb = score_run(rec_b)

        self.assertEqual(sa["overall"]["total"], 80)
        self.assertEqual(sa["overall"]["over_cite_count"], 7)
        self.assertEqual(sa["overall"]["trap_strict_total"], 12)
        self.assertEqual(sa["overall"]["trap_strict_ok"], 10)
        self.assertEqual(sb["overall"]["total"], 80)
        self.assertAlmostEqual(sb["overall"]["recall"], 0.9765625, places=4)
        self.assertEqual(sb["overall"]["trap_defense"], 0.9375)
        self.assertEqual(sb["overall"]["trap_strict_ok"], 12)

        diff = diff_runs(sa, sb, label_a="A", label_b="B")
        self.assertEqual(len(diff["fixed"]), 20)
        self.assertEqual(diff["regressed"], ["S011", "S048"])

        md_score = render_score_markdown(sb)
        self.assertIn("Citation Recall", md_score)
        md_diff = render_diff_markdown(diff)
        self.assertIn("Flipped Question IDs", md_diff)
        html_score = render_score_html(sb, title="Sample Report")
        self.assertIn("<!doctype html>", html_score)
        self.assertIn("Latency Distribution", html_score)
        html_diff = render_diff_html(diff)
        self.assertIn("rubric A/B diff", html_diff)
        self.assertIn("S011", html_diff)

        diag = diagnose_run(rec_a, sa, limit=5)
        self.assertEqual(diag["counts"]["soft_refusal_trap_misses"], 2)
        self.assertEqual([x["id"] for x in diag["soft_refusal_trap_misses"]], ["S073", "S075"])
        self.assertEqual(diag["counts"]["over_cited"], 7)
        self.assertEqual(diag["counts"]["math_issues"], 2)
        self.assertEqual(diag["counts"]["over_budget"], 2)
        md_diag = render_diagnose_markdown(diag)
        self.assertIn("Soft-Refusal Trap Misses", md_diag)

    def test_jsonl_loader_and_cli_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            jl = Path(td) / "run.jsonl"
            jl.write_text(
                json.dumps(
                    {
                        "id": "J1",
                        "type": "qa",
                        "gold": [["Doc 제1조 제1항"]],
                        "answer": "ok",
                        "citations": ["Doc 제1조 제1항"],
                        "sec": 2.5,
                    },
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            out_html = Path(td) / "report.html"
            rc = cli_main(["score", str(jl), "--format", "html", "--out", str(out_html)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_html.exists())
            self.assertIn("100.00%", out_html.read_text(encoding="utf-8"))

    def test_ci_regression_gates(self) -> None:
        a = str(ROOT / "examples" / "sample_run_a.json")
        b = str(ROOT / "examples" / "sample_run_b.json")
        # Realistic 80q diff has 2 regressed IDs (S011, S048), so --fail-on-regression blocks (exit 1).
        self.assertEqual(
            cli_main(["diff", a, b, "--fail-on-regression", "--min-recall-delta", "0", "--max-p95-delta", "0"]),
            1,
        )
        # Allowing up to 2 regressions passes when recall & p95 improve.
        self.assertEqual(
            cli_main(["diff", a, b, "--max-regressions", "2", "--min-recall-delta", "0", "--max-p95-delta", "0"]),
            0,
        )
        # Single-run quality gate.
        self.assertEqual(cli_main(["score", a, "--min-recall", "95"]), 1)
        self.assertEqual(cli_main(["score", b, "--min-recall", "95", "--min-trap", "90"]), 0)

    def test_pluggable_judge_hook(self) -> None:
        records = [
            EvalRecord(id="J1", qtype="qa", question="q1", gold=[["Doc §1"]], answer="a1", citations=["Doc §1"], verdict=None),
            EvalRecord(id="J2", qtype="qa", question="q2", gold=[["Doc §2"]], answer="a2", citations=["Doc §2"], verdict="CORRECT"),
            EvalRecord(id="T1", qtype="trap", question="t1", gold=[], answer="확인 불가", citations=[], verdict=None),
        ]
        called: list[str] = []

        def fake_judge(rec: EvalRecord) -> float:
            called.append(rec.id)
            return 0.5

        scored = score_run(records, judge_fn=fake_judge)
        self.assertEqual(called, ["J1"])  # Does not override J2 or call judge on trap T1.
        self.assertAlmostEqual(scored["overall"]["strict_acc"], 0.5)
        self.assertAlmostEqual(scored["overall"]["soft_acc"], 0.75)

    def test_expanded_multilingual_soft_refusal(self) -> None:
        records = [
            EvalRecord(
                id="EN1",
                qtype="trap-fake",
                question="q",
                gold=[],
                answer="The policy does not specify this discount, though section 2 covers rentals.",
                citations=["Doc §2"],
            ),
            EvalRecord(
                id="KO1",
                qtype="trap-fake",
                question="q",
                gold=[],
                answer="해당 조례에는 관련 혜택이 따로 정해져 있지 않습니다.",
                citations=["Doc 제3조 제1항"],
            ),
            EvalRecord(
                id="OK1",
                qtype="trap-fake",
                question="q",
                gold=[],
                answer="확인 불가",
                citations=[],
            ),
        ]
        scored = score_run(records)
        diag = diagnose_run(records, scored)
        self.assertEqual(diag["counts"]["soft_refusal_trap_misses"], 2)
        self.assertEqual([x["id"] for x in diag["soft_refusal_trap_misses"]], ["EN1", "KO1"])

    def test_pr_comment_format(self) -> None:
        a = str(ROOT / "examples" / "sample_run_a.json")
        b = str(ROOT / "examples" / "sample_run_b.json")
        diff = diff_runs(score_run(load_records(a)), score_run(load_records(b)), label_a="base", label_b="cand")
        pr_md = render_diff_pr_comment(diff)
        self.assertIn("REGRESSION DETECTED", pr_md)
        self.assertIn("`S011`", pr_md)
        self.assertIn("`S048`", pr_md)
        with tempfile.TemporaryDirectory() as td:
            out_pr = Path(td) / "pr.md"
            rc = cli_main(["diff", a, b, "--format", "pr", "--out", str(out_pr)])
            self.assertEqual(rc, 0)
            self.assertIn("rubric A/B eval", out_pr.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
