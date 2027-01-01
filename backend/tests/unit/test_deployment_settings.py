"""部署設定、既有 Runner 權杖相容性與金鑰輪替。"""
import pytest
from fastapi import Response
from pydantic import ValidationError

from scripts import seed_admin
from src import main
from src.core import secret_box
from src.core.config import DEFAULT_JWT_SECRET, Settings
from src.services import auth_service


def production(**overrides):
    values = dict(
        app_env="prod", jwt_secret_key="a" * 64, admin_password="example-only",
        runner_encryption_key=None, checklist_report_retention_days=None,
    )
    return Settings(_env_file=None, **(values | overrides))


@pytest.mark.parametrize(("overrides", "field"), [
    ({"jwt_secret_key": DEFAULT_JWT_SECRET}, "JWT_SECRET_KEY"),
    ({"jwt_secret_key": " " * 32}, "JWT_SECRET_KEY"),
    ({"admin_password": "admin"}, "ADMIN_PASSWORD"),
    ({"admin_password": "short"}, "ADMIN_PASSWORD"),
    ({"admin_password": "密" * 25}, "ADMIN_PASSWORD"),
    ({"runner_encryption_key": "a" * 64}, "RUNNER_ENCRYPTION_KEY"),
])
def test_prod_rejects_invalid_credentials_before_writes(tmp_path, overrides, field):
    reports = tmp_path / "reports"
    settings = production(execution_reports_dir=str(reports), **overrides)
    with pytest.raises(RuntimeError, match=field):
        main._check_startup_settings(settings)
    assert not reports.exists()


async def test_seed_validates_before_opening_database(monkeypatch):
    monkeypatch.setattr(seed_admin, "get_settings", lambda: production(admin_password="admin"))
    monkeypatch.setattr(seed_admin, "AsyncSessionLocal", lambda: pytest.fail("opened database"))
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        await seed_admin.seed()


def test_prod_retention_is_explicit(tmp_path, caplog):
    settings = production(execution_reports_dir=str(tmp_path))
    main._check_startup_settings(settings)
    assert "CHECKLIST_REPORT_RETENTION_DAYS" in caplog.text
    assert "RUNNER_ENCRYPTION_KEY" in caplog.text
    assert settings.jwt_secret_key not in caplog.text
    caplog.clear()
    main._check_startup_settings(production(
        execution_reports_dir=str(tmp_path), runner_encryption_key="b" * 64,
        checklist_report_retention_days=90,
    ))
    assert not caplog.records
    with pytest.raises(ValidationError):
        production(checklist_report_retention_days=0)


def test_prod_session_cookie(monkeypatch):
    monkeypatch.setattr(auth_service, "get_settings", production)
    response = Response()
    auth_service.set_auth_cookie(response, "session")
    attributes = response.headers["set-cookie"].lower().split("; ")
    assert {"httponly", "secure", "samesite=lax"} <= set(attributes)


def test_invalid_runner_key_is_redacted():
    with pytest.raises(ValidationError) as exc:
        production(runner_encryption_key="short-test-key")
    assert "short-test-key" not in str(exc.value)


def test_runner_key_migration_and_jwt_rotation(monkeypatch):
    old = production()
    monkeypatch.setattr(secret_box, "get_settings", lambda: old)
    legacy = secret_box.encrypt_secret("legacy")
    new = production(jwt_secret_key="b" * 64, runner_encryption_key=old.jwt_secret_key)
    new.validate_deployment()
    monkeypatch.setattr(secret_box, "get_settings", lambda: new)
    assert secret_box.decrypt_secret(legacy) == "legacy"
    recent = secret_box.encrypt_secret("recent")
    rotated = production(jwt_secret_key="c" * 64, runner_encryption_key=old.jwt_secret_key)
    monkeypatch.setattr(secret_box, "get_settings", lambda: rotated)
    assert secret_box.decrypt_secret(recent) == "recent"
    # 指定獨立金鑰後不再自動嘗試 JWT 金鑰。
    unrelated = production(runner_encryption_key="d" * 64)
    monkeypatch.setattr(secret_box, "get_settings", lambda: unrelated)
    with pytest.raises(secret_box.SecretDecryptError):
        secret_box.decrypt_secret(legacy)
