"""Deterministic arithmetic checker and numeric grounding validator.

Includes Korean date masking so expressions like '6월 1일 + 7일 = 6월 8일'
are never misread as '1 + 7 = 6'.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

_DATE_LIT = re.compile(r"(?:\d{2,4}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일")
_ART_REF = re.compile(r"제\s?\d+\s?(?:조(?:의\s?\d+)?|항|호)|별표\s?\d*")
_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(만|천|%)?")
_EXPR_TOK = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*(?:만|천|%)?|[+\-*/×÷x=()]|(?:\s+)"
)
_UNIT_MULT = {"만": 10000.0, "천": 1000.0, "%": 0.01}
_DEFAULT_CONSTS = frozenset({2.0, 10.0, 12.0, 100.0, 1000.0, 365.0})


@dataclass(frozen=True)
class ArithmeticIssue:
    """An expression whose stated result disagrees with exact evaluation."""

    expression: str
    stated: float
    expected: float


def _parse_num(token: str) -> float | None:
    m = _NUM.fullmatch(token.strip())
    if not m:
        return None
    try:
        base = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = m.group(2)
    return base * _UNIT_MULT[unit] if unit else base


def _tokenize_expr_runs(text: str) -> list[list[list[str]]]:
    """Extract chains separated by '=' containing at least one arithmetic operator."""
    cleaned = _DATE_LIT.sub(" ", text)
    # Strip trailing prose units between numbers and operators when adjacent.
    runs: list[list[list[str]]] = []
    cur: list[str] = []

    def flush() -> None:
        if "=" not in cur:
            cur.clear()
            return
        parts: list[list[str]] = []
        bucket: list[str] = []
        for tok in cur:
            if tok == "=":
                if bucket:
                    parts.append(bucket)
                    bucket = []
            else:
                bucket.append(tok)
        if bucket:
            parts.append(bucket)
        if len(parts) >= 2 and any(
            any(t in {"+", "-", "*", "/", "×", "÷", "x"} for t in p) for p in parts
        ):
            runs.append(parts)
        cur.clear()

    pos = 0
    for m in _EXPR_TOK.finditer(cleaned):
        if m.start() > pos:
            gap = cleaned[pos : m.start()].strip()
            # Allow short Korean unit words inside expressions (원, 일, 명, 개, 시간, 회, %)
            if gap and not re.fullmatch(r"(?:원|일|개월|년|시간|분|명|마리|개|대|회|%|퍼센트|배)", gap):
                flush()
        tok = m.group(0).strip()
        if tok:
            cur.append(tok)
        pos = m.end()
    flush()
    return runs


def _eval_tokens(tokens: list[str]) -> float | None:
    """Safely evaluate a flat arithmetic token list without using Python eval()."""
    if not tokens:
        return None
    # Collapse fraction literals like '100 / 1000' before lower-precedence '÷'
    # so prose expressions like '100/1,000 ÷ 25/1,000 = 4' evaluate as expected.
    collapsed: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "/" and collapsed and i + 1 < len(tokens):
            left = _parse_num(collapsed[-1])
            right = _parse_num(tokens[i + 1])
            if left is not None and right is not None and right != 0:
                collapsed[-1] = repr(left / right)
                i += 2
                continue
        collapsed.append(tok)
        i += 1

    normalized: list[str] = []
    for tok in collapsed:
        if tok in {"+", "-", "(", ")"}:
            normalized.append(tok)
        elif tok in {"*", "×", "x"}:
            normalized.append("*")
        elif tok in {"/", "÷"}:
            normalized.append("/")
        else:
            val = _parse_num(tok)
            if val is None:
                return None
            normalized.append(repr(val))

    # Reject dangling operators or empty parens.
    expr = " ".join(normalized)
    if not re.fullmatch(r"[0-9eE.+\-*/() ]+", expr):
        return None

    return _safe_arith_eval(normalized)


def _safe_arith_eval(tokens: list[str]) -> float | None:
    """Recursive-descent parser for +, -, *, / and parentheses."""
    idx = 0

    def peek() -> str | None:
        return tokens[idx] if idx < len(tokens) else None

    def consume() -> str:
        nonlocal idx
        tok = tokens[idx]
        idx += 1
        return tok

    def parse_expr() -> float | None:
        left = parse_term()
        if left is None:
            return None
        while peek() in {"+", "-"}:
            op = consume()
            right = parse_term()
            if right is None:
                return None
            left = left + right if op == "+" else left - right
        return left

    def parse_term() -> float | None:
        left = parse_factor()
        if left is None:
            return None
        while peek() in {"*", "/"}:
            op = consume()
            right = parse_factor()
            if right is None or (op == "/" and right == 0):
                return None
            left = left * right if op == "*" else left / right
        return left

    def parse_factor() -> float | None:
        tok = peek()
        if tok is None:
            return None
        if tok == "(":
            consume()
            val = parse_expr()
            if val is None or peek() != ")":
                return None
            consume()
            return val
        if tok == "-":
            consume()
            val = parse_factor()
            return -val if val is not None else None
        if tok == "+":
            consume()
            return parse_factor()
        consume()
        try:
            return float(tok)
        except ValueError:
            return None

    result = parse_expr()
    if result is None or idx != len(tokens):
        return None
    return result


def check_arithmetic(text: str, *, rel_tol: float = 0.005) -> tuple[list[ArithmeticIssue], set[float]]:
    """Verify inline arithmetic chains inside an answer.

    Returns:
        (issues, verified_values) where `issues` lists mismatched equations
        and `verified_values` holds values confirmed by matching equations.
    """
    issues: list[ArithmeticIssue] = []
    verified: set[float] = set()

    for parts in _tokenize_expr_runs(text):
        vals = [_eval_tokens(p) for p in parts]
        for left, right, left_tokens in zip(vals, vals[1:], parts):
            if left is None or right is None:
                continue
            if abs(left - right) <= max(abs(left), 1.0) * rel_tol:
                verified.add(left)
                verified.add(right)
            elif len(left_tokens) > 1:
                issues.append(
                    ArithmeticIssue(
                        expression="".join(left_tokens),
                        stated=right,
                        expected=left,
                    )
                )
    return issues, verified


def extract_values(text: str) -> set[float]:
    """Extract numeric literals outside statute/article references."""
    stripped = _ART_REF.sub(" ", _DATE_LIT.sub(" ", text))
    values: set[float] = set()
    for num, unit in _NUM.findall(stripped):
        try:
            raw = float(num.replace(",", ""))
        except ValueError:
            continue
        values.add(raw)
        if unit and unit != "%":
            values.add(raw * _UNIT_MULT[unit])
        elif unit == "%":
            values.add(raw * 0.01)
    return values


def is_derivable(
    target: float,
    source_values: Iterable[float],
    question_values: Iterable[float] = (),
    *,
    constants: Iterable[float] = _DEFAULT_CONSTS,
) -> bool:
    """Return True if `target` can be reached in 1–2 basic ops from grounded numbers.

    Also allows simple majority expressions (`x // 2 + 1`).
    """
    def r(x: float) -> float:
        return round(x, 6)

    src = {float(v) for v in source_values}
    qvals = {float(v) for v in question_values}
    consts = {float(c) for c in constants}

    pool = {r(x) for x in src | consts}
    with_majority = pool | {r((x // 2) + 1) for x in src if x >= 0}

    def one_step(v: float) -> bool:
        if r(v) in with_majority:
            return True
        for a in pool:
            candidates = (v - a, a - v, v + a, v * a)
            if any(r(c) in pool for c in candidates):
                return True
            if a != 0 and r(v / a) in pool:
                return True
            if v != 0 and r(a / v) in pool:
                return True
        return False

    if one_step(target):
        return True

    for q in qvals | consts:
        candidates = (target - q, target + q, q - target, target * q)
        if any(one_step(c) for c in candidates):
            return True
        if q != 0 and one_step(target / q):
            return True
    return False
