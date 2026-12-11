from datetime import date, datetime

from src.models.case_result import CaseResult
from src.models.execution_record import ExecutionRecord
from src.models.test_case import TestCase as Case
from src.models.test_checklist import TestChecklist as Checklist
from src.services.quality_metrics import quality_metrics


async def test_quality_metrics_matches_flaky_samples_by_version_and_runner(isolated_app):
    primary = "a" * 64
    async with isolated_app() as session:
        checklist = Checklist(name="QA", created_by="admin")
        test_case = Case(case_number="QA-001", name="Same scenario", main_steps="Check", created_by="admin")
        session.add_all([checklist, test_case])
        await session.flush()
        for index, (status, digest, runner_id) in enumerate([
            ("passed", primary, "runner1"), ("failed", primary, "runner1"), ("passed", primary, "runner1"),
            ("failed", "b" * 64, "runner1"), ("failed", primary, "runner2"), ("error", primary, "runner1"),
        ]):
            execution = ExecutionRecord(checklist_id=checklist.id, status="completed" if status == "passed" else "failed",
                                        finished_at=datetime(2026, 12, 5, 12, index))
            session.add(execution)
            await session.flush()
            session.add(CaseResult(execution_id=execution.id, test_case_id=test_case.id, status=status,
                                   script_sha256=digest, runner_environment_id=runner_id,
                                   runner_environment_name=runner_id, elapsed_ms=1000 + 100 * index))
        await session.commit()

    async with isolated_app() as session:
        data = await quality_metrics(session, date(2026, 12, 6), 7, 6)
    assert data["checked_cases"] == 5
    assert data["estimated_manual_hours"] == 0.5
    assert data["trend"][-2] == {"date": "2026-12-05", "passed": 2, "failed": 3, "checklist_runs": 6,
                                 "failed_runs": 4, "pass_rate": 40.0, "average_duration_ms": 1200}
    assert data["trend"][-1]["pass_rate"] is None
    assert [(item["samples"], item["flips"], item["runner_name"]) for item in data["flaky_candidates"]] == [
        (3, 2, "runner1"),
    ]
