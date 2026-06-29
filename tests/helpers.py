from __future__ import annotations

import re

from fastapi.testclient import TestClient


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF token not found"
    return match.group(1)


def login(client: TestClient) -> None:
    page = client.get("/login")
    token = csrf_from(page.text)
    response = client.post(
        "/login",
        data={
            "username": "elthinker",
            "password": "A-very-strong-test-password-123!",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
