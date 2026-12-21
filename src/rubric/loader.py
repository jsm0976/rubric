"""Load evaluation runs from generic JSON/JSONL or Fact Law benchmark reports."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EvalRecord:
    """Normalized representation of a single evaluated RAG question."""

    id: str
    question: str
    qtype: str
    gold: list[list[str]]
    answer: str
    citations: list[str]
    latency_sec: float = 0.0
    error: str | None = None
    verdict: str | None = None  # CORRECT | PARTIAL | WRONG | None
    unknown: bool | None = None
    leak: bool = False
    format_ok: bool = True
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_trap(self) -> bool:
        return len(self.gold) == 0

    @property
    def is_refusal(self) -> bool:
        if self.unknown is not None:
            return self.unknown
        return self.answer.strip().startswith("확인 불가") and len(self.citations) == 0


def _normalize_gold(value: Any) -> list[list[str]]:
    if not value:
        return []
    groups: list[list[str]] = []
    for item in value:
        if isinstance(item, str):
            groups.append([item])
        elif isinstance(item, list):
            alts = [str(x) for x in item if str(x).strip()]
            if alts:
                groups.append(alts)
    return groups


def _record_from_dict(row: dict[str, Any], index: int) -> EvalRecord:
    response = row.get("response") if isinstance(row.get("response"), dict) else {}
    answer = str(row.get("answer", response.get("answer", "")))
    citations_raw = row.get("citations", row.get("citation", response.get("citation", [])))
    citations = [str(c) for c in (citations_raw or [])]

    latency_raw = row.get("latency_sec", row.get("sec", row.get("elapsed_sec", 0.0)))
    try:
        latency = float(latency_raw or 0.0)
    except (TypeError, ValueError):
        latency = 0.0

    verdict_raw = row.get("verdict", row.get("content"))
    if isinstance(verdict_raw, (int, float)):
        verdict = "CORRECT" if verdict_raw == 1 else ("PARTIAL" if verdict_raw == 0.5 else "WRONG")
    elif isinstance(verdict_raw, str) and verdict_raw.strip():
        verdict = verdict_raw.strip().upper()
    else:
        verdict = None

    unknown_raw = row.get("unknown")
    unknown = bool(unknown_raw) if unknown_raw is not None else None

    leak = bool(row.get("leak", row.get("district_leak", False)))
    format_ok = bool(row.get("format_ok", True))
    err_raw = row.get("error")
    error = str(err_raw) if err_raw else None

    return EvalRecord(
        id=str(row.get("id", f"row-{index}")),
        question=str(row.get("question", "")),
        qtype=str(row.get("type", row.get("qtype", "unspecified")) or "unspecified"),
        gold=_normalize_gold(row.get("gold")),
        answer=answer,
        citations=citations,
        latency_sec=latency,
        error=error,
        verdict=verdict,
        unknown=unknown,
        leak=leak,
        format_ok=format_ok,
        raw=row,
    )


def load_records(path: str | Path) -> list[EvalRecord]:
    """Load records from JSON (list or `{\"rows\": [...]}`) or JSONL files."""
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")

    if file_path.suffix.lower() == ".jsonl":
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        data = json.loads(text)
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict) and isinstance(data.get("rows"), list):
            rows = data["rows"]
        else:
            raise ValueError(
                f"Unsupported evaluation format in {file_path}: expected a JSON list or an object with 'rows'."
            )

    return [_record_from_dict(row, idx) for idx, row in enumerate(rows, start=1)]
