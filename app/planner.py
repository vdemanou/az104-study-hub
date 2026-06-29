from __future__ import annotations

import math
from datetime import UTC, date, datetime
from typing import Any

from app.db import Database

DOMAIN_LABELS = {
    "identities_governance": "Manage Azure identities and governance",
    "storage": "Implement and manage storage",
    "compute": "Deploy and manage Azure compute resources",
    "networking": "Implement and manage virtual networking",
    "monitoring_backup": "Monitor and maintain Azure resources",
}

DOMAIN_WEIGHTS = {
    "identities_governance": 0.225,
    "storage": 0.175,
    "compute": 0.225,
    "networking": 0.175,
    "monitoring_backup": 0.125,
}


def domain_statistics(db: Database, user_id: int) -> list[dict[str, Any]]:
    rows = db.query_all(
        """
        SELECT q.domain,
               COUNT(a.id) AS answered,
               COALESCE(SUM(CASE WHEN a.id IS NOT NULL AND aq.is_correct = 1 THEN 1 ELSE 0 END), 0) AS correct
        FROM questions q
        LEFT JOIN attempt_questions aq ON aq.question_id = q.id
        LEFT JOIN attempts a ON a.id = aq.attempt_id AND a.user_id = ?
        WHERE q.enabled = 1 AND q.status IN ('curated', 'candidate')
        GROUP BY q.domain
        """,
        (user_id,),
    )
    by_domain = {row["domain"]: row for row in rows}
    result: list[dict[str, Any]] = []
    for domain, label in DOMAIN_LABELS.items():
        row = by_domain.get(domain)
        answered = int(row["answered"]) if row else 0
        correct = int(row["correct"]) if row else 0
        accuracy = round((correct / answered) * 100, 1) if answered else 0.0
        result.append(
            {
                "domain": domain,
                "label": label,
                "weight": int(DOMAIN_WEIGHTS[domain] * 100),
                "answered": answered,
                "correct": correct,
                "accuracy": accuracy,
            }
        )
    return result


def build_plan(db: Database, user_id: int, exam_date: str) -> dict[str, Any]:
    today = date.today()
    target = date.fromisoformat(exam_date)
    days_left = max(0, (target - today).days)
    due = db.query_one(
        "SELECT COUNT(*) AS count FROM review_cards WHERE user_id = ? AND due_at <= ?",
        (user_id, datetime.now(UTC).isoformat()),
    )["count"]
    unseen = db.query_one(
        """
        SELECT COUNT(*) AS count
        FROM questions q
        WHERE q.enabled = 1 AND q.status IN ('curated', 'candidate')
          AND q.question_type IN ('single', 'multiple', 'true_false')
          AND NOT EXISTS (
              SELECT 1 FROM attempt_questions aq
              JOIN attempts a ON a.id = aq.attempt_id
              WHERE aq.question_id = q.id AND a.user_id = ?
          )
        """,
        (user_id,),
    )["count"]
    stats = domain_statistics(db, user_id)
    weakest = min(stats, key=lambda item: item["accuracy"] if item["answered"] else -1)
    divisor = max(1, days_left)
    daily_target = max(10, math.ceil((int(unseen) + int(due)) / divisor))
    return {
        "exam_date": target.strftime("%B %d, %Y"),
        "days_left": days_left,
        "due": int(due),
        "unseen": int(unseen),
        "daily_target": min(daily_target, 50),
        "weakest": weakest,
        "domains": stats,
    }
