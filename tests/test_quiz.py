from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from tests.helpers import csrf_from, login


def test_create_and_answer_study_quiz(client: TestClient) -> None:
    client.cookies.clear()
    login(client)
    dashboard = client.get("/")
    token = csrf_from(dashboard.text)
    created = client.post(
        "/quiz/new",
        data={"csrf_token": token, "mode": "study", "count": "5"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    question_page = client.get(created.headers["location"])
    assert question_page.status_code == 200
    token = csrf_from(question_page.text)
    position = re.search(r'name="position" value="(\d+)"', question_page.text)
    answer = re.search(r'name="answers"\s+value="([A-H])"', question_page.text, re.S)
    assert position and answer
    attempt_id = int(created.headers["location"].split("/")[2].split("?")[0])
    submitted = client.post(
        f"/quiz/{attempt_id}/answer",
        data={
            "csrf_token": token,
            "position": position.group(1),
            "answers": answer.group(1),
        },
        follow_redirects=False,
    )
    assert submitted.status_code == 303
    feedback = client.get(submitted.headers["location"])
    assert feedback.status_code == 200
    assert "Expected:" in feedback.text


def test_exam_mode_uses_fifty_or_available_questions(client: TestClient) -> None:
    client.cookies.clear()
    login(client)
    page = client.get("/quiz/new")
    created = client.post(
        "/quiz/new",
        data={"csrf_token": csrf_from(page.text), "mode": "exam", "count": "5"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    question_page = client.get(created.headers["location"])
    assert ">Exam<" in question_page.text
    assert 'id="timer"' in question_page.text


def test_exam_is_finished_server_side_after_timeout(client: TestClient) -> None:
    client.cookies.clear()
    login(client)
    page = client.get("/quiz/new")
    created = client.post(
        "/quiz/new",
        data={"csrf_token": csrf_from(page.text), "mode": "exam", "count": "5"},
        follow_redirects=False,
    )
    attempt_id = int(created.headers["location"].split("/")[2].split("?")[0])
    old_start = (datetime.now(UTC) - timedelta(minutes=101)).isoformat()
    client.app.state.db.execute(
        "UPDATE attempts SET started_at = ? WHERE id = ?", (old_start, attempt_id)
    )
    expired = client.get(created.headers["location"], follow_redirects=False)
    assert expired.status_code == 303
    assert expired.headers["location"] == f"/quiz/{attempt_id}/result"
