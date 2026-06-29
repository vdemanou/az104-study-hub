from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.config import Settings
from app.db import Database, utcnow

REQUIRED_FIELDS = {
    "source_id",
    "prompt",
    "options",
    "correct_answers",
    "question_type",
    "domain",
    "status",
}


def _fingerprint(item: dict[str, Any]) -> str:
    supplied = item.get("fingerprint")
    if supplied:
        return str(supplied)
    normalized = "".join(character.lower() for character in item["prompt"] if character.isalnum())
    return hashlib.sha256(normalized.encode()).hexdigest()[:20]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.exists():
        return records
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            item = json.loads(line)
            missing = REQUIRED_FIELDS - set(item)
            if missing:
                raise ValueError(f"{path}:{line_number}: missing fields: {sorted(missing)}")
            records.append(item)
    return records


def seed_questions(db: Database, settings: Settings) -> dict[str, int]:
    files = [settings.seed_directory / "curated_questions.jsonl"]
    if settings.enable_imported_candidates:
        files.append(settings.seed_directory / "imported_questions.jsonl")

    inserted = 0
    updated = 0
    now = utcnow()
    with db.transaction() as conn:
        for path in files:
            for item in load_jsonl(path):
                visual = bool(item.get("requires_visual", False))
                enabled = bool(item.get("enabled", True))
                if visual and not settings.enable_unreviewed_visual_questions:
                    enabled = False
                existing = conn.execute(
                    "SELECT id FROM questions WHERE source_id = ?",
                    (item["source_id"],),
                ).fetchone()
                values = (
                    item.get("source_question_number"),
                    item["prompt"].strip(),
                    json.dumps(item.get("options", []), ensure_ascii=False),
                    json.dumps(item.get("correct_answers", []), ensure_ascii=False),
                    item.get("answer_text", ""),
                    item.get("explanation", ""),
                    json.dumps(item.get("references", []), ensure_ascii=False),
                    item["question_type"],
                    item["domain"],
                    item.get("topic", ""),
                    item["status"],
                    json.dumps(item.get("stale_flags", []), ensure_ascii=False),
                    int(visual),
                    json.dumps(item.get("source_pages", [])),
                    json.dumps(item.get("image_paths", [])),
                    int(enabled),
                    _fingerprint(item),
                    now,
                )
                if existing:
                    conn.execute(
                        """
                        UPDATE questions SET
                            source_question_number = ?, prompt = ?, options_json = ?,
                            correct_answers_json = ?, answer_text = ?, explanation = ?,
                            references_json = ?, question_type = ?, domain = ?, topic = ?,
                            status = ?, stale_flags_json = ?, requires_visual = ?,
                            source_pages_json = ?, image_paths_json = ?, enabled = ?,
                            fingerprint = ?, updated_at = ?
                        WHERE source_id = ?
                        """,
                        (*values, item["source_id"]),
                    )
                    updated += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO questions(
                            source_id, source_question_number, prompt, options_json,
                            correct_answers_json, answer_text, explanation, references_json,
                            question_type, domain, topic, status, stale_flags_json,
                            requires_visual, source_pages_json, image_paths_json, enabled,
                            fingerprint, created_at, updated_at
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (item["source_id"], *values[:-1], now, now),
                    )
                    inserted += 1
    return {"inserted": inserted, "updated": updated}
