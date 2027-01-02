"""Case-level trends. Count one result per case run, never an individual SQL row."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import Integer, cast, func, select

from src.models.case_result import CaseResult as Result
from src.models.execution_record import ExecutionRecord as Run
from src.models.test_case import TestCase


async def quality_report(db, days: int, source: str) -> dict:
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time(), timezone.utc)
    created = Result.created_at
    day = func.date(func.timezone("UTC", created) if db.get_bind().dialect.name == "postgresql" else created)
    conditions = [
        created >= start, created < start + timedelta(days=days),
        Run.status.in_(("completed", "failed", "error")),
        Result.status.in_(("passed", "failed", "error")),
    ]
    if source != "all":
        conditions.append(Run.checklist_id.is_not(None) if source == "checklist" else Run.source_case_id.is_not(None))
    passed = cast(Result.status == "passed", Integer)
    daily = select(
        day.label("day"), func.count().label("total"), func.sum(passed).label("passed"),
        func.sum(cast(Result.status == "error", Integer)).label("errors"),
        func.avg(Result.elapsed_ms).label("elapsed"),
    ).join_from(Result, Run).where(*conditions).group_by(day)
    counts = {str(row.day): row for row in (await db.execute(daily)).all()}
    trend = []
    for offset in range(days):
        date = (start.date() + timedelta(days=offset)).isoformat()
        row = counts.get(date)
        trend.append({
            "date": date, "total": row.total if row else 0, "passed": row.passed if row else 0,
            "errors": row.errors if row else 0,
            "average_ms": round(row.elapsed) if row and row.elapsed is not None else None,
        })

    # Use window functions to compute transitions in the DB, then return at most 20 groups.
    previous = func.lag(passed).over(
        partition_by=(Result.test_case_id, Result.case_version, Result.runner_environment_id),
        order_by=(created, Run.queued_at, Result.id),
    )
    series = select(
        Result.test_case_id, Result.case_version, Result.runner_environment_id,
        Result.runner_environment_name, passed.label("ok"), previous.label("previous"),
    ).join_from(Result, Run).where(*conditions).subquery()
    r = series.c
    changes = func.sum(cast(r.ok != r.previous, Integer))
    unstable = select(
        TestCase.id, TestCase.case_number, TestCase.name, TestCase.is_deleted, r.case_version,
        r.runner_environment_id, func.max(r.runner_environment_name).label("environment"),
        func.count().label("total"), func.sum(r.ok).label("passed"), changes.label("changes"),
    ).join_from(series, TestCase, TestCase.id == r.test_case_id).group_by(
        TestCase.id, TestCase.case_number, TestCase.name, TestCase.is_deleted,
        r.case_version, r.runner_environment_id,
    ).having(func.count() >= 3, changes >= 2).order_by(
        changes.desc(), func.count().desc(), TestCase.case_number, r.case_version, r.runner_environment_id,
    ).limit(20)
    return {"trend": trend, "unstable": [dict(row) for row in (await db.execute(unstable)).mappings()]}
