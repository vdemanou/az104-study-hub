from __future__ import annotations

from pathlib import Path

from tools.validate_bank import validate


def test_packaged_question_banks_are_structurally_valid() -> None:
    root = Path(__file__).resolve().parents[1]
    for name in ("curated_questions.jsonl", "imported_questions.jsonl"):
        count, errors, _stats = validate(root / "data" / name)
        assert count > 0
        assert errors == []
