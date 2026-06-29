from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status

from app.config import Settings
from app.db import Database, utcnow
from app.security import hash_password, verify_password


@dataclass(slots=True)
class User:
    id: int
    username: str


def ensure_admin_user(db: Database, settings: Settings) -> None:
    existing = db.query_one(
        "SELECT id, password_hash FROM users WHERE username = ?", (settings.admin_username,)
    )
    if existing is None:
        db.execute(
            "INSERT INTO users(username, password_hash, created_at) VALUES(?, ?, ?)",
            (settings.admin_username, hash_password(settings.admin_password), utcnow()),
        )


def authenticate(db: Database, username: str, password: str) -> User | None:
    row = db.query_one(
        "SELECT id, username, password_hash FROM users WHERE username = ?",
        (username,),
    )
    if row is None or not verify_password(row["password_hash"], password):
        return None
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (utcnow(), row["id"]))
    return User(id=row["id"], username=row["username"])


def get_db(request: Request) -> Database:
    return request.app.state.db


def current_user(request: Request, db: Database = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    row = db.query_one("SELECT id, username FROM users WHERE id = ?", (int(user_id),))
    if row is None:
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    return User(id=row["id"], username=row["username"])


def optional_user(request: Request, db: Database = Depends(get_db)) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    row = db.query_one("SELECT id, username FROM users WHERE id = ?", (int(user_id),))
    return User(id=row["id"], username=row["username"]) if row else None
