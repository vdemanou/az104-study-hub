from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path

from app.config import get_settings
from app.db import Database, utcnow
from app.security import hash_password
from app.seed import load_jsonl, seed_questions


def database() -> Database:
    settings = get_settings()
    db = Database(settings.database_path)
    db.initialize()
    return db


def set_password(username: str) -> None:
    first = getpass.getpass("New password: ")
    second = getpass.getpass("Confirm password: ")
    if first != second:
        raise SystemExit("Passwords do not match")
    if len(first) < 14:
        raise SystemExit("Password must contain at least 14 characters")
    db = database()
    changed = db.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (hash_password(first), username),
    )
    if not changed:
        raise SystemExit(f"Unknown user: {username}")
    print(f"Password updated for {username}")


def import_jsonl(path: Path) -> None:
    records = load_jsonl(path)
    db = database()
    now = utcnow()
    imported = 0
    with db.transaction() as conn:
        for item in records:
            conn.execute(
                """
                INSERT INTO questions(
                    source_id, source_question_number, prompt, options_json,
                    correct_answers_json, answer_text, explanation, references_json,
                    question_type, domain, topic, status, stale_flags_json,
                    requires_visual, source_pages_json, image_paths_json, enabled,
                    fingerprint, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    prompt=excluded.prompt, options_json=excluded.options_json,
                    correct_answers_json=excluded.correct_answers_json,
                    answer_text=excluded.answer_text, explanation=excluded.explanation,
                    references_json=excluded.references_json, question_type=excluded.question_type,
                    domain=excluded.domain, topic=excluded.topic, status=excluded.status,
                    stale_flags_json=excluded.stale_flags_json,
                    requires_visual=excluded.requires_visual,
                    source_pages_json=excluded.source_pages_json,
                    image_paths_json=excluded.image_paths_json,
                    enabled=excluded.enabled, fingerprint=excluded.fingerprint,
                    updated_at=excluded.updated_at
                """,
                (
                    item["source_id"],
                    item.get("source_question_number"),
                    item["prompt"],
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
                    int(bool(item.get("requires_visual", False))),
                    json.dumps(item.get("source_pages", [])),
                    json.dumps(item.get("image_paths", [])),
                    int(bool(item.get("enabled", True))),
                    item.get("fingerprint", item["source_id"]),
                    now,
                    now,
                ),
            )
            imported += 1
    print(f"Imported or updated {imported} questions")


def stats() -> None:
    db = database()
    for row in db.query_all(
        "SELECT status, domain, COUNT(*) AS count FROM questions GROUP BY status, domain ORDER BY status, domain"
    ):
        print(f"{row['status']:12} {row['domain']:24} {row['count']:4}")


def main() -> int:
    parser = argparse.ArgumentParser(description="AZ-104 Study Hub administration")
    sub = parser.add_subparsers(dest="command", required=True)
    password_parser = sub.add_parser("set-password")
    password_parser.add_argument("username")
    import_parser = sub.add_parser("import-jsonl")
    import_parser.add_argument("path", type=Path)
    sub.add_parser("seed")
    sub.add_parser("stats")
    args = parser.parse_args()
    if args.command == "set-password":
        set_password(args.username)
    elif args.command == "import-jsonl":
        import_jsonl(args.path)
    elif args.command == "seed":
        print(seed_questions(database(), get_settings()))
    elif args.command == "stats":
        stats()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
