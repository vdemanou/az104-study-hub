from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from random import SystemRandom
from typing import Any

from app.db import Database, utcnow

_RNG = SystemRandom()

ALLOWED_TYPES = ("single", "multiple", "true_false")
ALLOWED_STATUSES = ("curated", "candidate")
EXAM_DURATION_SECONDS = 100 * 60


def _placeholders(values: list[str] | tuple[str, ...]) -> str:
    return ",".join("?" for _ in values)


def select_questions(
    db: Database,
    user_id: int,
    count: int,
    domains: list[str],
    mode: str,
) -> list[int]:
    params: list[Any] = [*ALLOWED_STATUSES, *ALLOWED_TYPES]
    where = [
        "q.enabled = 1",
        f"q.status IN ({_placeholders(ALLOWED_STATUSES)})",
        f"q.question_type IN ({_placeholders(ALLOWED_TYPES)})",
        "q.correct_answers_json != '[]'",
    ]
    if domains:
        where.append(f"q.domain IN ({_placeholders(domains)})")
        params.extend(domains)

    if mode == "review":
        where.append(
            "EXISTS (SELECT 1 FROM review_cards rc WHERE rc.question_id = q.id "
            "AND rc.user_id = ? AND rc.due_at <= ?)"
        )
        params.extend([user_id, datetime.now(UTC).isoformat()])

    selection_query = f"""
        SELECT q.id,
               COALESCE((
                   SELECT SUM(CASE WHEN aq.is_correct = 1 THEN 1 ELSE 0 END) * 1.0 / COUNT(*)
                   FROM attempt_questions aq
                   JOIN attempts a ON a.id = aq.attempt_id
                   WHERE aq.question_id = q.id AND a.user_id = ?
               ), -1.0) AS accuracy,
               COALESCE((
                   SELECT COUNT(*) FROM attempt_questions aq
                   JOIN attempts a ON a.id = aq.attempt_id
                   WHERE aq.question_id = q.id AND a.user_id = ?
               ), 0) AS seen
        FROM questions q
        WHERE {" AND ".join(where)}
        """  # nosec B608
    rows = db.query_all(selection_query, (user_id, user_id, *params))
    if not rows:
        return []

    # Unseen and weak questions are intentionally favored while retaining randomness.
    weighted: list[tuple[int, float]] = []
    for row in rows:
        seen = int(row["seen"])
        accuracy = float(row["accuracy"])
        weight = 4.0 if seen == 0 else max(1.0, 3.0 - accuracy * 2.0)
        weighted.append((int(row["id"]), weight))

    chosen: list[int] = []
    pool = weighted.copy()
    for _ in range(min(count, len(pool))):
        ids = [item[0] for item in pool]
        weights = [item[1] for item in pool]
        selected = _RNG.choices(ids, weights=weights, k=1)[0]
        chosen.append(selected)
        pool = [item for item in pool if item[0] != selected]
    return chosen


def create_attempt(
    db: Database,
    user_id: int,
    mode: str,
    question_ids: list[int],
    domains: list[str],
) -> int:
    with db.transaction() as conn:
        cursor = conn.execute(
            """
            INSERT INTO attempts(user_id, mode, started_at, total, domain_filter_json)
            VALUES(?, ?, ?, ?, ?)
            """,
            (user_id, mode, utcnow(), len(question_ids), json.dumps(domains)),
        )
        attempt_id = int(cursor.lastrowid)
        conn.executemany(
            """
            INSERT INTO attempt_questions(attempt_id, question_id, position)
            VALUES(?, ?, ?)
            """,
            [
                (attempt_id, question_id, position)
                for position, question_id in enumerate(question_ids, 1)
            ],
        )
    return attempt_id


def get_attempt(db: Database, attempt_id: int, user_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id))
    return dict(row) if row else None


def get_attempt_question(
    db: Database,
    attempt_id: int,
    user_id: int,
    position: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    row = db.query_one(
        """
        SELECT
            q.id AS question_id, q.source_id, q.source_question_number, q.prompt,
            q.options_json, q.correct_answers_json, q.answer_text, q.explanation,
            q.references_json, q.question_type, q.domain, q.topic, q.status,
            q.stale_flags_json, q.requires_visual, q.source_pages_json,
            q.image_paths_json, q.enabled, q.fingerprint, q.created_at, q.updated_at,
            aq.id AS attempt_question_id, aq.position AS attempt_position,
            aq.submitted_answer_json AS attempt_submitted_answer_json,
            aq.is_correct AS attempt_is_correct, aq.answered_at AS attempt_answered_at
        FROM attempt_questions aq
        JOIN attempts a ON a.id = aq.attempt_id
        JOIN questions q ON q.id = aq.question_id
        WHERE aq.attempt_id = ? AND a.user_id = ? AND aq.position = ?
        """,
        (attempt_id, user_id, position),
    )
    if not row:
        return None
    question = {
        "id": row["question_id"],
        "source_id": row["source_id"],
        "source_question_number": row["source_question_number"],
        "prompt": row["prompt"],
        "options": json.loads(row["options_json"] or "[]"),
        "correct_answers": json.loads(row["correct_answers_json"] or "[]"),
        "answer_text": row["answer_text"],
        "explanation": row["explanation"],
        "references": json.loads(row["references_json"] or "[]"),
        "question_type": row["question_type"],
        "domain": row["domain"],
        "topic": row["topic"],
        "status": row["status"],
        "stale_flags": json.loads(row["stale_flags_json"] or "[]"),
        "requires_visual": bool(row["requires_visual"]),
        "source_pages": json.loads(row["source_pages_json"] or "[]"),
        "image_paths": json.loads(row["image_paths_json"] or "[]"),
        "enabled": bool(row["enabled"]),
        "fingerprint": row["fingerprint"],
    }
    attempt_question = {
        "id": row["attempt_question_id"],
        "position": row["attempt_position"],
        "submitted_answer": json.loads(row["attempt_submitted_answer_json"] or "[]"),
        "is_correct": None
        if row["attempt_is_correct"] is None
        else bool(row["attempt_is_correct"]),
        "answered_at": row["attempt_answered_at"],
    }
    return question, attempt_question


def answer_question(
    db: Database,
    user_id: int,
    attempt_id: int,
    position: int,
    answers: list[str],
) -> bool:
    item = get_attempt_question(db, attempt_id, user_id, position)
    if not item:
        raise ValueError("Question not found")
    question, attempt_question = item
    if attempt_question["answered_at"]:
        return bool(attempt_question["is_correct"])
    submitted = sorted(set(answers))
    expected = sorted(set(question["correct_answers"]))
    is_correct = submitted == expected
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE attempt_questions
            SET submitted_answer_json = ?, is_correct = ?, answered_at = ?
            WHERE id = ?
            """,
            (json.dumps(submitted), int(is_correct), utcnow(), attempt_question["id"]),
        )
        _update_review_card(conn, user_id, question["id"], is_correct)
    return is_correct


def _update_review_card(conn: Any, user_id: int, question_id: int, is_correct: bool) -> None:
    row = conn.execute(
        "SELECT * FROM review_cards WHERE user_id = ? AND question_id = ?",
        (user_id, question_id),
    ).fetchone()
    now = datetime.now(UTC)
    if row is None:
        repetitions = 1 if is_correct else 0
        interval = 1 if is_correct else 0
        ease = 2.5 if is_correct else 2.3
        lapses = 0 if is_correct else 1
    else:
        repetitions = int(row["repetitions"])
        interval = int(row["interval_days"])
        ease = float(row["ease_factor"])
        lapses = int(row["lapses"])
        if is_correct:
            repetitions += 1
            interval = (
                1 if repetitions == 1 else 3 if repetitions == 2 else max(4, round(interval * ease))
            )
            ease = min(3.0, ease + 0.05)
        else:
            repetitions = 0
            interval = 0
            ease = max(1.3, ease - 0.2)
            lapses += 1
    due = now + (timedelta(days=interval) if is_correct else timedelta(hours=12))
    conn.execute(
        """
        INSERT INTO review_cards(
            user_id, question_id, due_at, interval_days, ease_factor,
            repetitions, lapses, last_result, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, question_id) DO UPDATE SET
            due_at = excluded.due_at,
            interval_days = excluded.interval_days,
            ease_factor = excluded.ease_factor,
            repetitions = excluded.repetitions,
            lapses = excluded.lapses,
            last_result = excluded.last_result,
            updated_at = excluded.updated_at
        """,
        (
            user_id,
            question_id,
            due.isoformat(),
            interval,
            ease,
            repetitions,
            lapses,
            int(is_correct),
            now.isoformat(),
        ),
    )


def finish_attempt(db: Database, attempt_id: int, user_id: int) -> dict[str, Any]:
    attempt = get_attempt(db, attempt_id, user_id)
    if not attempt:
        raise ValueError("Attempt not found")
    if attempt["completed_at"]:
        return attempt_summary(db, attempt_id, user_id)
    now = datetime.now(UTC)
    started = datetime.fromisoformat(attempt["started_at"])
    score_row = db.query_one(
        """
        SELECT COUNT(*) AS answered,
               COALESCE(SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END), 0) AS score
        FROM attempt_questions WHERE attempt_id = ?
        """,
        (attempt_id,),
    )
    db.execute(
        """
        UPDATE attempts SET completed_at = ?, duration_seconds = ?, score = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            now.isoformat(),
            max(0, int((now - started).total_seconds())),
            int(score_row["score"]),
            attempt_id,
            user_id,
        ),
    )
    return attempt_summary(db, attempt_id, user_id)


def attempt_summary(db: Database, attempt_id: int, user_id: int) -> dict[str, Any]:
    attempt = get_attempt(db, attempt_id, user_id)
    if not attempt:
        raise ValueError("Attempt not found")
    rows = db.query_all(
        """
        SELECT aq.position, aq.submitted_answer_json, aq.is_correct,
               q.id, q.prompt, q.options_json, q.correct_answers_json,
               q.explanation, q.references_json, q.domain, q.source_id, q.status
        FROM attempt_questions aq
        JOIN questions q ON q.id = aq.question_id
        WHERE aq.attempt_id = ? ORDER BY aq.position
        """,
        (attempt_id,),
    )
    questions = []
    for row in rows:
        item = dict(row)
        item["submitted_answer"] = json.loads(item.pop("submitted_answer_json") or "[]")
        item["options"] = json.loads(item.pop("options_json"))
        item["correct_answers"] = json.loads(item.pop("correct_answers_json"))
        item["references"] = json.loads(item.pop("references_json"))
        questions.append(item)
    score = sum(1 for item in questions if item["is_correct"] == 1)
    answered = sum(1 for item in questions if item["submitted_answer"])
    return {
        **attempt,
        "score": score,
        "answered": answered,
        "percentage": round(score / max(1, int(attempt["total"])) * 100, 1),
        "questions": questions,
    }
