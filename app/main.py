from __future__ import annotations

import json
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, status
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.auth import User, authenticate, current_user, ensure_admin_user, get_db
from app.config import Settings, get_settings
from app.db import Database, row_to_question, utcnow
from app.planner import DOMAIN_LABELS, build_plan
from app.quiz import (
    EXAM_DURATION_SECONDS,
    answer_question,
    attempt_summary,
    create_attempt,
    finish_attempt,
    get_attempt,
    get_attempt_question,
    select_questions,
)
from app.security import LoginLimiter, ensure_csrf_token, verify_csrf_token
from app.seed import seed_questions

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))
TEMPLATES.env.globals["domain_labels"] = DOMAIN_LABELS


class SecurityHeadersMiddleware:
    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: object, send: object) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"strict-origin-when-cross-origin"),
                        (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                        (b"cross-origin-opener-policy", b"same-origin"),
                        (b"cross-origin-resource-policy", b"same-origin"),
                        (b"x-permitted-cross-domain-policies", b"none"),
                        (b"x-robots-tag", b"noindex, nofollow"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; img-src 'self' data:; style-src 'self'; "
                            b"script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                            b"base-uri 'self'; form-action 'self'",
                        ),
                    ]
                )
                if not scope.get("path", "").startswith("/static/") and not any(
                    name.lower() == b"cache-control" for name, _ in headers
                ):
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    db = Database(settings.database_path)
    db.initialize()
    ensure_admin_user(db, settings)
    seed_questions(db, settings)
    app.state.settings = settings
    app.state.db = db
    app.state.login_limiter = LoginLimiter(
        max_attempts=settings.login_max_attempts,
        window_seconds=settings.login_window_seconds,
    )
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.add_middleware(GZipMiddleware, minimum_size=1000)
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        max_age=settings.session_max_age_seconds,
        same_site="strict",
        https_only=settings.secure_cookies,
        session_cookie="az104_session",
    )
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_host_list)
    application.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    return application


app = create_app()


@app.exception_handler(HTTPException)
async def browser_http_exception_handler(request: Request, exc: HTTPException) -> Response:
    if exc.status_code == status.HTTP_401_UNAUTHORIZED and "text/html" in request.headers.get(
        "accept", ""
    ):
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    return await http_exception_handler(request, exc)


def template_context(
    request: Request, user: User | None = None, **extra: object
) -> dict[str, object]:
    return {
        "request": request,
        "user": user,
        "csrf_token": ensure_csrf_token(request),
        "settings": request.app.state.settings,
        **extra,
    }


@app.get("/healthz", include_in_schema=False)
def healthz(request: Request) -> JSONResponse:
    db: Database = request.app.state.db
    try:
        result = db.query_one("SELECT 1 AS ok")
        healthy = bool(result and result["ok"] == 1)
    except sqlite3.Error:
        healthy = False
    return JSONResponse(
        {"status": "ok" if healthy else "error", "time": datetime.now(UTC).isoformat()},
        status_code=200 if healthy else 503,
    )


@app.get("/login")
def login_page(request: Request) -> Response:
    if request.session.get("user_id"):
        return RedirectResponse(url="/", status_code=303)
    return TEMPLATES.TemplateResponse(
        request=request,
        name="login.html",
        context=template_context(request),
    )


@app.post("/login")
def login(
    request: Request,
    username: Annotated[str, Form(min_length=1, max_length=128)],
    password: Annotated[str, Form(min_length=1, max_length=512)],
    csrf_token: Annotated[str, Form()],
    db: Database = Depends(get_db),
) -> Response:
    verify_csrf_token(request, csrf_token)
    limiter: LoginLimiter = request.app.state.login_limiter
    client_host = request.client.host if request.client else "unknown"
    key = f"{client_host}:{username.lower()}"
    limiter.check(key)
    user = authenticate(db, username.strip(), password)
    if user is None:
        limiter.register_failure(key)
        return TEMPLATES.TemplateResponse(
            request=request,
            name="login.html",
            context=template_context(request, error="Invalid username or password."),
            status_code=401,
        )
    limiter.clear(key)
    request.session.clear()
    request.session["user_id"] = user.id
    ensure_csrf_token(request)
    return RedirectResponse(url="/", status_code=303)


@app.post("/logout")
def logout(request: Request, csrf_token: Annotated[str, Form()]) -> Response:
    verify_csrf_token(request, csrf_token)
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@app.get("/")
def dashboard(
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    settings: Settings = request.app.state.settings
    plan = build_plan(db, user.id, settings.exam_date)
    totals = db.query_one(
        """
        SELECT COUNT(*) AS attempts,
               COALESCE(SUM(score), 0) AS correct,
               COALESCE(SUM(total), 0) AS total
        FROM attempts WHERE user_id = ? AND completed_at IS NOT NULL
        """,
        (user.id,),
    )
    recent = db.query_all(
        """
        SELECT id, mode, started_at, score, total, duration_seconds
        FROM attempts WHERE user_id = ? AND completed_at IS NOT NULL
        ORDER BY id DESC LIMIT 5
        """,
        (user.id,),
    )
    overall_accuracy = (
        round(int(totals["correct"]) / max(1, int(totals["total"])) * 100, 1) if totals else 0.0
    )
    return TEMPLATES.TemplateResponse(
        request=request,
        name="dashboard.html",
        context=template_context(
            request,
            user,
            plan=plan,
            totals=totals,
            overall_accuracy=overall_accuracy,
            recent=recent,
        ),
    )


@app.get("/quiz/new")
def quiz_new_page(request: Request, user: User = Depends(current_user)) -> Response:
    return TEMPLATES.TemplateResponse(
        request=request,
        name="quiz_new.html",
        context=template_context(request, user),
    )


@app.post("/quiz/new")
async def quiz_new(
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    form = await request.form()
    verify_csrf_token(request, str(form.get("csrf_token", "")))
    mode = str(form.get("mode", "study"))
    if mode not in {"study", "exam", "review"}:
        raise HTTPException(status_code=400, detail="Unsupported quiz mode")
    try:
        requested_count = int(str(form.get("count", "10")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid question count") from exc
    count = 50 if mode == "exam" else max(1, min(requested_count, 50))
    domains = [value for value in form.getlist("domains") if value in DOMAIN_LABELS]
    question_ids = select_questions(db, user.id, count, domains, mode)
    if not question_ids:
        return TEMPLATES.TemplateResponse(
            request=request,
            name="quiz_new.html",
            context=template_context(
                request,
                user,
                error="No eligible questions matched this selection. Try another domain or mode.",
            ),
            status_code=400,
        )
    attempt_id = create_attempt(db, user.id, mode, question_ids, domains)
    return RedirectResponse(url=f"/quiz/{attempt_id}?position=1", status_code=303)


@app.get("/quiz/{attempt_id}")
def quiz_question(
    attempt_id: int,
    request: Request,
    position: int = Query(default=1, ge=1),
    review: bool = Query(default=False),
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    attempt = get_attempt(db, attempt_id, user.id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Attempt not found")
    if attempt["completed_at"]:
        return RedirectResponse(url=f"/quiz/{attempt_id}/result", status_code=303)
    elapsed = max(
        0, int((datetime.now(UTC) - datetime.fromisoformat(attempt["started_at"])).total_seconds())
    )
    if attempt["mode"] == "exam" and elapsed >= EXAM_DURATION_SECONDS:
        finish_attempt(db, attempt_id, user.id)
        return RedirectResponse(url=f"/quiz/{attempt_id}/result", status_code=303)
    if position > int(attempt["total"]):
        finish_attempt(db, attempt_id, user.id)
        return RedirectResponse(url=f"/quiz/{attempt_id}/result", status_code=303)
    item = get_attempt_question(db, attempt_id, user.id, position)
    if not item:
        raise HTTPException(status_code=404, detail="Question not found")
    question, attempt_question = item
    show_feedback = bool(review and attempt["mode"] == "study" and attempt_question["answered_at"])
    return TEMPLATES.TemplateResponse(
        request=request,
        name="quiz_question.html",
        context=template_context(
            request,
            user,
            attempt=attempt,
            question=question,
            attempt_question=attempt_question,
            position=position,
            show_feedback=show_feedback,
            exam_seconds_remaining=max(0, EXAM_DURATION_SECONDS - elapsed),
        ),
    )


@app.post("/quiz/{attempt_id}/answer")
async def quiz_answer(
    attempt_id: int,
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    form = await request.form()
    verify_csrf_token(request, str(form.get("csrf_token", "")))
    try:
        position = int(str(form.get("position", "1")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid question position") from exc
    answers = [str(value)[:32] for value in form.getlist("answers")[:10]]
    attempt = get_attempt(db, attempt_id, user.id)
    if not attempt or attempt["completed_at"]:
        raise HTTPException(status_code=404, detail="Active attempt not found")
    elapsed = max(
        0, int((datetime.now(UTC) - datetime.fromisoformat(attempt["started_at"])).total_seconds())
    )
    if attempt["mode"] == "exam" and elapsed >= EXAM_DURATION_SECONDS:
        finish_attempt(db, attempt_id, user.id)
        return RedirectResponse(url=f"/quiz/{attempt_id}/result", status_code=303)
    answer_question(db, user.id, attempt_id, position, answers)
    if attempt["mode"] == "study":
        return RedirectResponse(
            url=f"/quiz/{attempt_id}?position={position}&review=true", status_code=303
        )
    next_position = position + 1
    if next_position > int(attempt["total"]):
        finish_attempt(db, attempt_id, user.id)
        return RedirectResponse(url=f"/quiz/{attempt_id}/result", status_code=303)
    return RedirectResponse(url=f"/quiz/{attempt_id}?position={next_position}", status_code=303)


@app.post("/quiz/{attempt_id}/finish")
def quiz_finish(
    attempt_id: int,
    request: Request,
    csrf_token: Annotated[str, Form()],
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    verify_csrf_token(request, csrf_token)
    finish_attempt(db, attempt_id, user.id)
    return RedirectResponse(url=f"/quiz/{attempt_id}/result", status_code=303)


@app.get("/quiz/{attempt_id}/result")
def quiz_result(
    attempt_id: int,
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    summary = attempt_summary(db, attempt_id, user.id)
    if not summary["completed_at"]:
        summary = finish_attempt(db, attempt_id, user.id)
    return TEMPLATES.TemplateResponse(
        request=request,
        name="quiz_result.html",
        context=template_context(request, user, summary=summary),
    )


@app.get("/review")
def review_page(
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    due = db.query_one(
        "SELECT COUNT(*) AS count FROM review_cards WHERE user_id = ? AND due_at <= ?",
        (user.id, datetime.now(UTC).isoformat()),
    )["count"]
    weak = db.query_all(
        """
        SELECT q.id, q.prompt, q.domain, rc.lapses, rc.due_at, rc.last_result
        FROM review_cards rc JOIN questions q ON q.id = rc.question_id
        WHERE rc.user_id = ? AND (rc.last_result = 0 OR rc.lapses > 1)
        ORDER BY rc.lapses DESC, rc.due_at ASC LIMIT 20
        """,
        (user.id,),
    )
    return TEMPLATES.TemplateResponse(
        request=request,
        name="review.html",
        context=template_context(request, user, due=int(due), weak=weak),
    )


@app.get("/bank")
def question_bank(
    request: Request,
    domain: str = Query(default=""),
    status_filter: str = Query(default=""),
    query: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    conditions = ["1 = 1"]
    params: list[object] = []
    if domain in DOMAIN_LABELS:
        conditions.append("q.domain = ?")
        params.append(domain)
    if status_filter in {"curated", "candidate", "needs_review", "legacy"}:
        conditions.append("q.status = ?")
        params.append(status_filter)
    if query:
        conditions.append("q.prompt LIKE ?")
        params.append(f"%{query}%")
    per_page = 20
    offset = (page - 1) * per_page
    total = db.query_one(
        f"SELECT COUNT(*) AS count FROM questions q WHERE {' AND '.join(conditions)}",  # nosec B608
        params,
    )["count"]
    bank_query = f"""
        SELECT q.id, q.source_id, q.prompt, q.domain, q.status, q.question_type,
               q.requires_visual, q.enabled,
               CASE WHEN b.question_id IS NULL THEN 0 ELSE 1 END AS bookmarked
        FROM questions q
        LEFT JOIN bookmarks b ON b.question_id = q.id AND b.user_id = ?
        WHERE {" AND ".join(conditions)}
        ORDER BY CASE q.status WHEN 'curated' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END,
                 q.id
        LIMIT ? OFFSET ?
        """  # nosec B608
    rows = db.query_all(bank_query, (user.id, *params, per_page, offset))
    return TEMPLATES.TemplateResponse(
        request=request,
        name="bank.html",
        context=template_context(
            request,
            user,
            questions=rows,
            domain=domain,
            status_filter=status_filter,
            query=query,
            page=page,
            total=int(total),
            pages=max(1, (int(total) + per_page - 1) // per_page),
        ),
    )


@app.get("/bank/{question_id}")
def question_detail(
    question_id: int,
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    row = db.query_one("SELECT * FROM questions WHERE id = ?", (question_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Question not found")
    question = row_to_question(row)
    bookmark = db.query_one(
        "SELECT note FROM bookmarks WHERE user_id = ? AND question_id = ?",
        (user.id, question_id),
    )
    return TEMPLATES.TemplateResponse(
        request=request,
        name="question_detail.html",
        context=template_context(
            request,
            user,
            question=question,
            bookmark=bookmark,
        ),
    )


@app.post("/bank/{question_id}/bookmark")
def bookmark_question(
    question_id: int,
    request: Request,
    csrf_token: Annotated[str, Form()],
    note: Annotated[str, Form(max_length=5000)] = "",
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    verify_csrf_token(request, csrf_token)
    now = utcnow()
    with db.transaction() as conn:
        existing = conn.execute(
            "SELECT 1 FROM bookmarks WHERE user_id = ? AND question_id = ?",
            (user.id, question_id),
        ).fetchone()
        if existing and not note.strip():
            conn.execute(
                "DELETE FROM bookmarks WHERE user_id = ? AND question_id = ?",
                (user.id, question_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO bookmarks(user_id, question_id, note, created_at, updated_at)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(user_id, question_id) DO UPDATE SET
                    note = excluded.note, updated_at = excluded.updated_at
                """,
                (user.id, question_id, note.strip(), now, now),
            )
    return RedirectResponse(url=f"/bank/{question_id}", status_code=303)


@app.get("/question-images/{filename}")
def question_image(
    filename: str,
    request: Request,
    _user: User = Depends(current_user),
) -> Response:
    safe_name = os.path.basename(filename)
    if safe_name != filename or not safe_name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        raise HTTPException(status_code=400, detail="Invalid image name")
    settings: Settings = request.app.state.settings
    path = (settings.question_image_directory / safe_name).resolve()
    base = settings.question_image_directory.resolve()
    if base not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/export/progress")
def export_progress(
    request: Request,
    user: User = Depends(current_user),
    db: Database = Depends(get_db),
) -> Response:
    payload = {
        "exported_at": utcnow(),
        "username": user.username,
        "attempts": [
            dict(row)
            for row in db.query_all("SELECT * FROM attempts WHERE user_id = ?", (user.id,))
        ],
        "attempt_questions": [
            dict(row)
            for row in db.query_all(
                """
                SELECT aq.* FROM attempt_questions aq JOIN attempts a ON a.id = aq.attempt_id
                WHERE a.user_id = ?
                """,
                (user.id,),
            )
        ],
        "review_cards": [
            dict(row)
            for row in db.query_all("SELECT * FROM review_cards WHERE user_id = ?", (user.id,))
        ],
        "bookmarks": [
            dict(row)
            for row in db.query_all("SELECT * FROM bookmarks WHERE user_id = ?", (user.id,))
        ],
    }
    filename = f"az104-progress-{datetime.now(UTC).date().isoformat()}.json"
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
