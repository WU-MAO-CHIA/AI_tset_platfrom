from datetime import datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from src.execution.worker import emit_queue_positions
from src.models.execution_event import ExecutionEvent
from src.models.execution_record import ExecutionRecord
from src.services.notification_service import enqueue_execution_notice


async def record_cancellation(
    db: AsyncSession, record: ExecutionRecord, event_name: str, message: str,
) -> None:
    db.add(ExecutionEvent(
        execution_id=record.id,
        event=event_name,
        payload={
            "event": event_name,
            "execution_id": record.id,
            "status": record.status,
            "message": message,
            "__done__": True,
        },
    ))
    await enqueue_execution_notice(db, record)


async def cancel_pending_executions(db: AsyncSession, execution_ids: list[str]) -> list[str]:
    ids = list(dict.fromkeys(execution_ids))
    cancelled = set()
    finished_at = datetime.now()
    # Keep each UPDATE below SQLite's parameter limit while using one transaction.
    for start in range(0, len(ids), 500):
        records = await db.scalars(
            update(ExecutionRecord)
            .where(ExecutionRecord.id.in_(ids[start:start + 500]), ExecutionRecord.status == "pending")
            .values(status="cancelled", finished_at=finished_at)
            .returning(ExecutionRecord),
            execution_options={"populate_existing": True},
        )
        for record in records:
            await record_cancellation(db, record, "execution_cancelled", "已取消排隊")
            cancelled.add(record.id)
    if cancelled:
        await emit_queue_positions(db)
    return [execution_id for execution_id in ids if execution_id in cancelled]
