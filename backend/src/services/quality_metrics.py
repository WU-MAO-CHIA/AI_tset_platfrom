from datetime import date, datetime, time, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.case_result import CaseResult
from src.models.execution_record import ExecutionRecord
from src.models.test_case import TestCase


_CASE_OUTCOMES = ("passed", "failed")
_RUN_OUTCOMES = ("completed", "failed", "error", "interrupted")


async def quality_metrics(db: AsyncSession, today: date, days: int, manual_minutes: float) -> dict:
    start = today - timedelta(days=days - 1)
    executions = select(ExecutionRecord.id, ExecutionRecord.finished_at, ExecutionRecord.status).where(
        ExecutionRecord.execution_type == "checklist", ExecutionRecord.status.in_(_RUN_OUTCOMES),
        ExecutionRecord.finished_at >= datetime.combine(start, time.min),
        ExecutionRecord.finished_at < datetime.combine(today + timedelta(days=1), time.min),
    ).cte("quality_executions")
    runs_by_day = await db.execute(select(
        func.date(executions.c.finished_at).label("day"), func.count().label("runs"),
        func.sum(case((executions.c.status == "completed", 0), else_=1)).label("failed_runs"),
    ).group_by("day"))
    run_counts = {row.day: (row.runs, row.failed_runs) for row in runs_by_day}

    cases_by_day = await db.execute(select(
        func.date(executions.c.finished_at).label("day"),
        func.sum(case((CaseResult.status == "passed", 1), else_=0)).label("passed"),
        func.sum(case((CaseResult.status == "failed", 1), else_=0)).label("failed"),
        func.avg(case((CaseResult.status.in_(_CASE_OUTCOMES), CaseResult.elapsed_ms))).label("average_ms"),
    ).select_from(executions.join(CaseResult, CaseResult.execution_id == executions.c.id)).group_by("day"))
    counts = {row.day: (row.passed, row.failed, row.average_ms) for row in cases_by_day}
    trend = []
    checked_cases = 0
    for offset in range(days):
        day = (start + timedelta(days=offset)).isoformat()
        passed, failed, average = counts.get(day, (0, 0, None))
        checked_cases += passed + failed
        runs, failed_runs = run_counts.get(day, (0, 0))
        trend.append({
            "date": day, "passed": passed, "failed": failed, "checklist_runs": runs, "failed_runs": failed_runs,
            "pass_rate": round(100 * passed / (passed + failed), 1) if passed + failed else None,
            "average_duration_ms": round(average) if average is not None else None,
        })

    variant = (CaseResult.test_case_id, CaseResult.case_version, CaseResult.script_sha256, CaseResult.runner_environment_id)
    results = select(
        *variant, CaseResult.runner_environment_name, CaseResult.status,
        func.lag(CaseResult.status).over(partition_by=variant, order_by=(executions.c.finished_at, executions.c.id)).label("previous"),
    ).select_from(executions.join(CaseResult, CaseResult.execution_id == executions.c.id)).where(
        CaseResult.status.in_(_CASE_OUTCOMES), CaseResult.script_sha256.is_not(None),
    ).cte("quality_outcomes")
    flips = func.sum(case((results.c.previous != results.c.status, 1), else_=0))
    samples = func.count()
    instability = await db.execute(select(
        TestCase.id, TestCase.case_number, TestCase.name, results.c.case_version, results.c.script_sha256,
        func.max(results.c.runner_environment_name).label("runner"), flips.label("flips"), samples.label("samples"),
    ).join(TestCase, TestCase.id == results.c.test_case_id).group_by(
        TestCase.id, TestCase.case_number, TestCase.name, results.c.case_version,
        results.c.script_sha256, results.c.runner_environment_id,
    ).having(flips > 0).order_by((flips / (samples - 1)).desc(), samples.desc(), TestCase.case_number).limit(20))

    return {
        "days": days, "trend": trend, "checked_cases": checked_cases,
        "estimated_manual_hours": round(checked_cases * manual_minutes / 60, 2),
        "flaky_candidates": [{
            "case_id": row.id, "case_number": row.case_number, "case_name": row.name,
            "case_version": row.case_version, "script_sha256": row.script_sha256, "runner_name": row.runner,
            "flips": row.flips, "samples": row.samples,
            "flip_rate": round(100 * row.flips / (row.samples - 1), 1),
        } for row in instability],
    }
