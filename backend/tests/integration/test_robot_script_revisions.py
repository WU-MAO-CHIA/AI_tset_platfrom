from httpx import ASGITransport, AsyncClient

from src.api import robot_script_revisions
from src.main import app
from src.models.case_result import CaseResult
from src.models.execution_record import ExecutionRecord
from src.models.test_case import TestCase as Case
from src.repositories.robot_script_repo import script_digest
from src.services.explore_session_store import create_session


async def test_revisions_keep_edits_and_guard_restore_and_ai_locator_repair(isolated_app, admin_headers, monkeypatch):
    original = "*** Test Cases ***\nFind element\n    Click    css=#old\n"
    edited = original.replace("#old", "#edited")
    repaired = original.replace("#old", "#current")

    class Provider:
        async def complete(self, _prompt):
            return '{"old_locator":"css=#old","new_locator":"css=#current"}'

    explored = []

    class Explorer:
        def __init__(self, *, read_only, goto_timeout_ms):
            assert read_only

        async def start(self):
            explored.append("start")

        async def goto(self, url):
            explored.append(url)

        async def snapshot(self):
            return {"elements": [
                {"xpath_unique": False, "recommended": "css=#ambiguous"},
                {"xpath_unique": True, "recommended": "css=#current"},
            ]}

        async def close(self):
            explored.append("close")

    monkeypatch.setattr(robot_script_revisions, "get_provider", lambda *_args: Provider())
    monkeypatch.setattr(robot_script_revisions, "PageExplorerService", Explorer)
    monkeypatch.setattr(robot_script_revisions, "validate_explore_url", lambda url: url)
    async with isolated_app() as session:
        case = Case(case_number="REV-001", name="Find element", main_steps="Find", created_by="admin")
        session.add(case)
        await session.flush()
        failure = ExecutionRecord(source_case_id=case.id, execution_type="trial_run", status="failed")
        session.add(failure)
        await session.flush()
        session.add(CaseResult(execution_id=failure.id, test_case_id=case.id, status="failed",
                               failure_message="Locator css=#old was not found", script_sha256=script_digest(original)))
        await session.commit()

    exploration = create_session(case.id, "https://example.test", ["find element"])
    exploration.update(status="done", catalog=[{"status": "found", "recommended": "css=#current"}])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        url = f"/api/v1/cases/{case.id}/robot-script"
        for code in (original, edited):
            assert (await client.put(url, headers=admin_headers, json={"rf_code": code})).status_code == 200
        listing = (await client.get(f"{url}/revisions", headers=admin_headers)).json()
        changed, first = listing["items"]
        assert first["saved_by"] == "admin"
        assert changed["sha256"] == script_digest(edited)
        saved = (await client.get(f"{url}/revisions/{first['id']}", headers=admin_headers)).json()
        assert "-    Click    css=#edited" in saved["diff"]
        assert "+    Click    css=#old" in saved["diff"]
        qa_url = "https://example.test/qa"
        refresh_request = {"execution_id": failure.id, "page_url": qa_url}
        stale = await client.post(f"{url}/repair-exploration", headers=admin_headers, json=refresh_request)
        assert stale.status_code == 409
        assert explored == []

        restore = f"{url}/revisions/{first['id']}/restore"
        blocked = await client.post(restore, headers=admin_headers, json={"expected_sha256": first["sha256"]})
        assert blocked.status_code == 409
        restored = await client.post(restore, headers=admin_headers, json={"expected_sha256": saved["current_sha256"]})
        assert restored.json()["rf_code"] == original

        context = {"execution_id": failure.id, "exploration_id": exploration["session_id"]}
        proposed = await client.post(f"{url}/repair-proposal", headers=admin_headers, json=context)
        assert proposed.status_code == 200, proposed.text
        refreshed = await client.post(f"{url}/repair-exploration", headers=admin_headers, json=refresh_request)
        assert refreshed.status_code == 200, refreshed.text
        assert explored == ["start", qa_url, "close"]
        context["exploration_id"] = refreshed.json()["exploration_id"]
        change = {**context, **{key: proposed.json()[key] for key in ("old_locator", "new_locator", "expected_sha256")}}
        outside = await client.post(f"{url}/apply-repair", headers=admin_headers, json={**change, "new_locator": "css=#fake"})
        assert outside.status_code == 422
        applied = await client.post(f"{url}/apply-repair", headers=admin_headers, json=change)
        assert applied.json()["rf_code"] == repaired
        listing = (await client.get(f"{url}/revisions", headers=admin_headers)).json()
        assert [row["action"] for row in listing["items"]] == ["repaired", "restored", "saved", "saved"]
        assert listing["current_sha256"] == script_digest(repaired)
