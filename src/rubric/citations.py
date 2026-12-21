"""Citation parsing, matching, and over-citation penalty scoring.

Supports multiple citation styles:
  - ``kr-legal``: Korean statute/ordinance citations (e.g., '서울특별시 ... 조례 제6조 제2항', '별표 3')
  - ``section``: Document + section/page anchors (e.g., 'paper.pdf#p12', 'docs/guide.md §3.2', 'RFC 9110 §9.3')
  - ``exact``: Normalized string equality only
  - ``auto`` (default): Detects ``kr-legal``, then ``section``, else falls back to normalized equality
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal, Mapping, Sequence

CitationStyle = Literal["auto", "kr-legal", "section", "exact"]

_WS = re.compile(r"\s+")
_KO_ARTICLE = re.compile(
    r"^(?P<doc>.+?)\s+(?:제\s*(?P<art>\d+)\s*조(?:\s*의\s*(?P<subart>\d+))?"
    r"(?:\s*제\s*(?P<para>\d+)\s*항)?(?:\s*제\s*(?P<item>\d+)\s*호)?|"
    r"(?P<annex>별표\s*\d*))$"
)
_SECTION_REF = re.compile(
    r"^(?P<doc>.+?)(?:\s*#\s*(?P<hash>[^\s#]+)|\s+(?:§|sec\.?|section|p\.?|page)\s*(?P<sec>[A-Za-z0-9.\-_]+))$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedCitation:
    """Normalized citation key suitable for exact and partial matching."""

    raw: str
    doc: str
    kind: str = "exact"
    article: str | None = None
    paragraph: str | None = None
    item: str | None = None
    is_annex: bool = False


def normalize_text(value: str) -> str:
    return _WS.sub(" ", value.strip()).lower()


def load_aliases(path: str | Path) -> dict[str, str]:
    """Load a JSON mapping of document aliases to canonical names."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Alias file must be a JSON object mapping alias -> canonical document name.")
    return {normalize_text(str(k)): normalize_text(str(v)) for k, v in raw.items()}


def _canonical_doc(doc: str, aliases: Mapping[str, str] | None = None) -> str:
    norm = normalize_text(doc)
    if not aliases:
        return norm
    # Support callers passing un-normalized alias dictionaries.
    if norm in aliases:
        return normalize_text(aliases[norm])
    for k, v in aliases.items():
        if normalize_text(k) == norm:
            return normalize_text(v)
    return norm


def parse_citation(
    raw: str,
    *,
    style: CitationStyle = "auto",
    aliases: Mapping[str, str] | None = None,
) -> ParsedCitation:
    """Parse a citation according to ``style`` and optional document ``aliases``."""
    cleaned = _WS.sub(" ", raw.strip())
    if style == "exact":
        return ParsedCitation(raw=cleaned, doc=_canonical_doc(cleaned, aliases), kind="exact")

    if style in ("auto", "kr-legal"):
        match = _KO_ARTICLE.match(cleaned)
        if match:
            doc = _canonical_doc(match.group("doc"), aliases)
            annex = match.group("annex")
            if annex:
                return ParsedCitation(
                    raw=cleaned,
                    doc=doc,
                    kind="kr-legal",
                    article=_WS.sub("", annex),
                    is_annex=True,
                )
            art = match.group("art")
            subart = match.group("subart")
            article_key = f"{art}의{subart}" if subart else art
            return ParsedCitation(
                raw=cleaned,
                doc=doc,
                kind="kr-legal",
                article=article_key,
                paragraph=match.group("para"),
                item=match.group("item"),
                is_annex=False,
            )
        if style == "kr-legal":
            return ParsedCitation(raw=cleaned, doc=_canonical_doc(cleaned, aliases), kind="kr-legal")

    if style in ("auto", "section"):
        sm = _SECTION_REF.match(cleaned)
        if sm:
            anchor = sm.group("hash") or sm.group("sec")
            return ParsedCitation(
                raw=cleaned,
                doc=_canonical_doc(sm.group("doc"), aliases),
                kind="section",
                article=normalize_text(anchor),
            )

    return ParsedCitation(raw=cleaned, doc=_canonical_doc(cleaned, aliases), kind="exact")


def match_score(
    predicted: str,
    expected: str,
    *,
    style: CitationStyle = "auto",
    aliases: Mapping[str, str] | None = None,
) -> float:
    """Score how closely a predicted citation matches an expected citation.

    Returns:
        1.0 for an exact match (including paragraph/item/annex/section),
        0.5 when document matches and article/section partially overlaps,
        0.0 otherwise.
    """
    p = parse_citation(predicted, style=style, aliases=aliases)
    g = parse_citation(expected, style=style, aliases=aliases)

    if normalize_text(p.raw) == normalize_text(g.raw):
        return 1.0
    if p.doc != g.doc:
        return 0.0

    if p.kind == "section" or g.kind == "section":
        if p.article is not None and g.article is not None and p.article == g.article:
            return 1.0
        # Same document, different section/page anchor.
        return 0.5

    if p.is_annex or g.is_annex:
        if p.is_annex and g.is_annex and p.article == g.article:
            return 1.0
        if p.is_annex and g.is_annex and (p.article == "별표" or g.article == "별표"):
            return 0.5
        return 0.0

    if p.article is None or g.article is None or p.article != g.article:
        return 0.0

    if g.paragraph is None:
        return 1.0
    if p.paragraph == g.paragraph:
        if g.item is None or p.item == g.item:
            return 1.0
        return 0.5
    return 0.5


def normalize_gold_groups(gold: Sequence[Sequence[str] | str]) -> list[list[str]]:
    """Normalize gold citations into groups of acceptable alternatives."""
    groups: list[list[str]] = []
    for slot in gold:
        if isinstance(slot, str):
            groups.append([slot])
        else:
            alts = [str(item) for item in slot if str(item).strip()]
            if alts:
                groups.append(alts)
    return groups


def score_citations(
    predicted: Sequence[str],
    gold: Sequence[Sequence[str] | str],
    *,
    over_cite_slack: int = 2,
    allowed_docs: Iterable[str] | None = None,
    style: CitationStyle = "auto",
    aliases: Mapping[str, str] | None = None,
) -> dict[str, float | int | bool]:
    """Compute recall, strict/soft precision, F1, exact match, penalty score, and leak flag."""
    groups = normalize_gold_groups(gold)
    pred_list = [str(c).strip() for c in predicted if str(c).strip()]

    if not groups:
        return {
            "recall": 0.0,
            "precision": 0.0,
            "soft_precision": 0.0,
            "f1": 0.0,
            "exact": False,
            "over_cite": False,
            "penalty_score": 0.0,
            "leak": False,
        }

    slot_scores = [
        max((match_score(p, alt, style=style, aliases=aliases) for p in pred_list for alt in slot), default=0.0)
        for slot in groups
    ]
    recall = sum(slot_scores) / len(groups)

    all_alts = [alt for slot in groups for alt in slot]
    if pred_list:
        exact_hits = sum(
            1 for p in pred_list if any(match_score(p, alt, style=style, aliases=aliases) == 1.0 for alt in all_alts)
        )
        soft_sum = sum(
            max((match_score(p, alt, style=style, aliases=aliases) for alt in all_alts), default=0.0) for p in pred_list
        )
        precision = exact_hits / len(pred_list)
        soft_precision = soft_sum / len(pred_list)
    else:
        precision = 0.0
        soft_precision = 0.0

    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    exact = precision == 1.0 and recall == 1.0

    cap = len(groups) + over_cite_slack
    over_cite = len(pred_list) > cap
    penalty_score = recall * (cap / len(pred_list)) if over_cite else recall

    leak = False
    if allowed_docs is not None:
        allowed_norm = {_canonical_doc(d, aliases) for d in allowed_docs}
        leak = any(parse_citation(p, style=style, aliases=aliases).doc not in allowed_norm for p in pred_list)

    return {
        "recall": recall,
        "precision": precision,
        "soft_precision": soft_precision,
        "f1": f1,
        "exact": exact,
        "over_cite": over_cite,
        "penalty_score": penalty_score,
        "leak": leak,
    }
