from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from src.core.security import create_access_token, create_captcha_token
from src.main import app
from src.models.case_chat_message import CaseChatMessage
from src.models.case_result import CaseResult
from src.models.execution_record import ExecutionRecord
from src.models.robot_script import RobotScript
from src.models.test_case import TestCase
from src.models.user import User
from src.repositories.app_setting_repo import AppSettingRepository
from src.services.execution_service import ExecutionService, _resolve_case_variables
from src.services.project_settings import POLICY_KEY, variables_key
from src.services.runner_environment_service import RunnerEnvironmentService


@pytest.fixture
async def client(admin_headers):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1/", headers=admin_headers) as c:
        yield c


async def test_quality_grouping_and_gaps(client, isolated_app):
    now = (datetime.now(timezone.utc) - timedelta(days=1)).replace(hour=12, minute=0, second=0)
    async with isolated_app() as db:
        case = TestCase(case_number="A-1", name="訂單", main_steps="test", created_by="admin")
        db.add(case)
        await db.flush()
        for i, result in enumerate(["passed", "failed", "passed", "error", "failed", "passed", "failed", "failed"]):
            run = ExecutionRecord(source_case_id=case.id, status="running" if i == 6 else "completed")
            db.add(run)
            await db.flush()
            db.add(CaseResult(
                execution_id=run.id, test_case_id=case.id, status=result, elapsed_ms=100,
                created_at=now + timedelta(seconds=i, days=-15 if i == 7 else 0),
                runner_environment_id="B" if i == 4 else "A", case_version=2 if i == 5 else 1,
            ))
        await db.commit()
    data = (await client.get("admin/quality?days=7&source=trial")).json()
    assert len(data["trend"]) == 7
    assert sum(d["total"] for d in data["trend"]) == 6
    assert data["trend"][-2]["average_ms"] == 100
    assert sum(d["errors"] for d in data["trend"]) == 1
    assert data["trend"][0]["average_ms"] is None
    [row] = data["unstable"]
    assert (row["total"], row["passed"], row["changes"], row["runner_environment_id"]) == (4, 2, 3, "A")
    assert not (await client.get("admin/quality?source=checklist")).json()["unstable"]
    assert (await client.get("admin/quality?days=99")).status_code == 422


async def test_variables_and_precedence(client, isolated_app):
    url = "admin/runner-variables/builtin-linux"
    assert (await client.get(url)).json() == {"variables": {}}
    assert (await client.get("admin/runner-variables/missing")).status_code == 404
    for bad in ({"BASE_URL": "a", "baseUrl": "b"}, {"${ID}": ""}, {"false": "1"}):
        assert (await client.put(url, json={"variables": bad})).status_code == 422
    payload = {"variables": {"BASE_URL": "https://qa.test"}}
    assert (await client.put(url, json=payload)).json() == payload
    async with isolated_app() as db:
        record = await AppSettingRepository(db).get(variables_key("builtin-linux"))
        assert "qa.test" not in record.encrypted_value
        target = await RunnerEnvironmentService(db).resolve("builtin-linux")
        assert target.variables == payload["variables"]
        assert _resolve_case_variables([], {"baseUrl": "manual"}, {"BASE_URL": "sql"},
                                       environment=target.variables) == {"BASE_URL": "manual"}
    assert (await client.put(url, json={"variables": {}})).json() == {"variables": {}}


async def test_policy_filters_context_and_blocks_unapproved_calls(client, isolated_app, monkeypatch):
    fake = AsyncMock()
    fake.complete_with_messages.return_value = "---MESSAGE---\nok\n---RF_CODE---\n...\n---END---"
    monkeypatch.setattr("src.api.cases.get_provider", lambda *args: fake)
    policy = {"mode": "ollama", "text_only": True, "allowed_models": ["ollama:qa", "claude-test"]}
    assert (await client.put("admin/ai-policy", json=policy)).json() == policy
    assert (await client.get("admin/ai-policy")).json() == policy
    chat = {"message": "check", "history": [{"role": "user", "content": "PRIVATE"}],
            "rf_code": "PRIVATE", "catalog": [{"goal": "PRIVATE", "recommended": "PRIVATE"}]}
    for model in ("ollama:other", "claude-test"):
        assert (await client.post("cases/chat-preview", json={**chat, "llm_model": model})).status_code == 403
        assert (await client.put("admin/active-model", json={"model": model})).status_code == 403
    fake.complete_with_messages.assert_not_awaited()
    assert (await client.put("admin/active-model", json={"model": "ollama:qa"})).status_code == 200
    assert (await client.post("cases/chat-preview", json=chat)).status_code == 200
    fake.complete_with_messages.assert_awaited_once()
    assert "PRIVATE" not in str(fake.complete_with_messages.await_args)
    assert (await client.post("internal/captcha/solve", json={"prompt": "x", "image_base64": "eA=="},
                              headers={"Authorization": f"Bearer {create_captcha_token()}"})).status_code == 403
    monkeypatch.setattr("src.core.llm_provider.get_provider", lambda *_: pytest.fail("Unexpected AI analysis"))
    async with isolated_app() as db:
        await ExecutionService._trigger_ai_analysis(db, "c", "case", "err", "PRIVATE")
    await client.put("admin/ai-policy", json={**policy, "mode": "off"})
    assert (await client.get("llm-models")).json() == {"models": [], "default": ""}
    assert (await client.post("cases/chat-preview", json=chat)).status_code == 403
    async with isolated_app() as db:
        record = await AppSettingRepository(db).get(POLICY_KEY)
        record.encrypted_value = "corrupt"
        await db.commit()
    assert (await client.post("cases/chat-preview", json=chat)).status_code == 503


async def test_restricted_saved_case_ignores_history_script_and_page(client, isolated_app, monkeypatch):
    async with isolated_app() as db:
        case = TestCase(case_number="QA-001", name="case", main_steps="PRIVATE", created_by="admin")
        db.add(case)
        await db.flush()
        db.add(CaseChatMessage(case_id=case.id, role="user", content="PRIVATE history"))
        db.add(RobotScript(test_case_id=case.id, rf_code="PRIVATE script"))
        await db.commit()
    fake = AsyncMock()
    fake.complete_with_messages.return_value = "---MESSAGE---\nok\n---RF_CODE---\n...\n---END---"
    monkeypatch.setattr("src.api.cases.get_provider", lambda *args: fake)
    monkeypatch.setattr("src.services.page_explorer_service.validate_explore_url",
                        lambda *_: pytest.fail("Blocked exploration should not resolve DNS"))
    await client.put("admin/ai-policy", json={"mode": "all", "text_only": True, "allowed_models": []})
    url = f"cases/{case.id}"
    launch = await client.post(url + "/explore-page", json={"url": "https://qa.test", "goals": ["form"]})
    assert launch.status_code == 403
    response = await client.post(url + "/chat", json={"message": "new task", "catalog": [{"goal": "PRIVATE"}]})
    assert response.status_code == 200
    fake.complete_with_messages.assert_awaited_once()
    assert "PRIVATE" not in str(fake.complete_with_messages.await_args)
    assert fake.complete_with_messages.await_args.args[0] == [{"role": "user", "content": "new task"}]


async def test_admin_only(client, isolated_app):
    async with isolated_app() as db:
        db.add(User(username="qa", hashed_password="x", role="editor"))
        await db.commit()
    client.headers["Authorization"] = f"Bearer {create_access_token(sub='qa', role='editor')}"
    for path in ("admin/ai-policy", "admin/quality", "admin/runner-variables/builtin-linux"):
        assert (await client.get(path)).status_code == 403
    assert (await client.put("admin/runner-variables/builtin-linux", json={"variables": {}})).status_code == 403
