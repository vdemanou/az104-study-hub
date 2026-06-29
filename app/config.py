from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AZ-104 Study Hub"
    environment: str = "production"
    domain: str = "az.thefountainlaw.com"
    database_path: Path = Path("/data/az104.db")
    seed_directory: Path = Path("/app/data")
    question_image_directory: Path = Path("/data/question-images")
    session_secret: str = ""
    session_secret_file: Path | None = None
    admin_username: str = "elthinker"
    admin_password: str = ""
    admin_password_file: Path | None = None
    exam_date: str = "2026-07-15"
    secure_cookies: bool = True
    session_max_age_seconds: int = 43200
    login_max_attempts: int = 5
    login_window_seconds: int = 900
    trusted_hosts: str = "az.thefountainlaw.com,app,localhost,127.0.0.1,testserver"
    enable_imported_candidates: bool = True
    enable_unreviewed_visual_questions: bool = False

    @model_validator(mode="after")
    def load_secret_files(self) -> Settings:
        if self.session_secret_file:
            self.session_secret = self.session_secret_file.read_text(encoding="utf-8").strip()
        if self.admin_password_file:
            self.admin_password = self.admin_password_file.read_text(encoding="utf-8").strip()
        if len(self.session_secret) < 32:
            raise ValueError(
                "SESSION_SECRET or SESSION_SECRET_FILE must provide at least 32 characters"
            )
        if len(self.admin_password) < 14:
            raise ValueError(
                "ADMIN_PASSWORD or ADMIN_PASSWORD_FILE must provide at least 14 characters"
            )
        return self

    @field_validator("environment")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        if value not in {"development", "test", "production"}:
            raise ValueError("environment must be development, test, or production")
        return value

    @property
    def trusted_host_list(self) -> list[str]:
        return [item.strip() for item in self.trusted_hosts.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
