from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import csrf_from, login


def test_protected_route_redirects_to_login(client: TestClient) -> None:
    client.cookies.clear()
    response = client.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_security_headers_are_present(client: TestClient) -> None:
    response = client.get("/login")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


def test_login_rejects_invalid_csrf(client: TestClient) -> None:
    client.cookies.clear()
    response = client.post(
        "/login",
        data={"username": "elthinker", "password": "wrong", "csrf_token": "invalid"},
    )
    assert response.status_code == 403


def test_login_and_logout(client: TestClient) -> None:
    client.cookies.clear()
    login(client)
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    token = csrf_from(dashboard.text)
    logout = client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
    assert logout.status_code == 303
    assert logout.headers["location"] == "/login"


def test_settings_can_load_file_backed_secrets(tmp_path) -> None:
    from app.config import Settings

    session_file = tmp_path / "session"
    password_file = tmp_path / "password"
    password_value = "A-unique-password-from-a-file-123!"  # noqa: S105
    session_file.write_text("s" * 64, encoding="utf-8")
    password_file.write_text(password_value, encoding="utf-8")
    settings = Settings(
        _env_file=None,
        session_secret="",
        session_secret_file=session_file,
        admin_password="",
        admin_password_file=password_file,
    )
    assert settings.session_secret == "s" * 64
    assert settings.admin_password == password_value
