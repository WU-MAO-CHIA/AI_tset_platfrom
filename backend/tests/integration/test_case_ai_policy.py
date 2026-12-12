from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.api import cases
from src.core import llm_provider
from src.core.config import get_settings
from src.core.security import create_access_token
from src.main import app
from src.models.case_chat_message import CaseChatMessage
from src.models.test_case import TestCase as Case
from src.models.user import User
from src.services.execution_service import ExecutionService


async def test_category_policy_applies_to_previews_saved_cases_and_failed_runs(isolated_app, admin_headers, monkeypatch):
    models_called = []

    class Provider:
        async def complete(self, prompt):
            return "*** Test Cases ***\nExample\n    Log    example"

    def provider_for(model, _settings):
        models_called.append(model)
        return Provider()

    monkeypatch.setattr(cases, "get_provider", provider_for)
    monkeypatch.setattr(llm_provider, "get_provider", provider_for)
    monkeypatch.setattr(get_settings(), "ollama_base_url", "http://ollama.example.test")
    category = "ERP acceptance"
    local_model = "ollama:qa-model:8b"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=admin_headers) as client:
        created = await client.post("/api/v1/admin/system-categories", json={"name": category})
        assert created.status_code == 201, created.text
        category_id = created.json()["id"]
        policy_url = f"/api/v1/admin/system-categories/{category_id}/ai-policy"
        updated = await client.put(policy_url, json={"ai_policy": "local_only", "ollama_model": local_model})
        assert updated.status_code == 200, updated.text
        async with isolated_app() as session:
            case = Case(case_number="ERP-AI-01", name="Approve order", main_steps="Approve", system_category=category,
                        created_by="admin")
            session.add_all([case, User(username="editor", hashed_password="unused", role="editor")])
            await session.commit()
            case_id = case.id

        cases_url = "/api/v1/cases"
        preview_url = f"{cases_url}/preview-rf"
        preview = {"main_steps": "Find order", "llm_model": "cloud-requested-model"}
        response = await client.post(preview_url, json={**preview, "system_category": category})
        assert response.status_code == 200, response.text
        response = await client.post(preview_url, json={**preview, "case_id": case_id, "system_category": "other"})
        assert response.status_code == 200, response.text
        assert models_called == [local_model, local_model]

        async with isolated_app() as session:
            await ExecutionService._trigger_ai_analysis(session, case_id, "Approve order", "failed", "")
            assert await session.scalar(select(CaseChatMessage.id))
        assert models_called == [local_model] * 3

        editor = {"Authorization": f"Bearer {create_access_token(sub='editor', role='editor')}"}
        assert (await client.put(policy_url, json={"ai_policy": "inherit"}, headers=editor)).status_code == 403
        case_url = f"{cases_url}/{case_id}"
        assert (await client.put(case_url, json={"system_category": ""}, headers=editor)).status_code == 403

        assert (await client.put(policy_url, json={"ai_policy": "disabled"})).status_code == 200
        for route, payload in (
            (preview_url, {**preview, "system_category": category}),
            (f"{cases_url}/chat-preview", {"message": "Find order", "system_category": category}),
            (f"{case_url}/chat", {"message": "Find order", "system_category": "other"}),
            (f"{case_url}/ai-complete", {"partial_steps": "Find order"}),
        ):
            blocked = await client.post(route, json=payload)
            assert blocked.status_code == 403, blocked.text

        async with isolated_app() as session:
            await ExecutionService._trigger_ai_analysis(session, case_id, "Approve order", "failed", "")
        assert models_called == [local_model] * 3

        unscoped = await client.post(preview_url, json=preview)
        assert unscoped.status_code == 200, unscoped.text
        assert models_called[-1] == "cloud-requested-model"
