from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.core.database import get_db
from src.core.dependencies import require_admin
from src.execution.recovery import TERMINAL_STATUSES
from src.models.case_result import CaseResult
from src.models.ci_token import CIToken
from src.models.execution_record import ExecutionRecord
from src.models.test_checklist import TestChecklist
from src.scheduling.timing import as_utc
from src.services.execution_service import ExecutionService
from src.services.junit_report import render_junit


router = APIRouter(prefix="/ci", tags=["ci"])
admin_router = APIRouter(prefix="/admin/ci-tokens", tags=["ci"], dependencies=[Depends(require_admin)])
_bearer = HTTPBearer(auto_error=False, scheme_name="CI token")


class TokenRequest(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    checklist_id: str = Field(min_length=1, max_length=36)
    expires_in_days: int = Field(default=90, ge=1, le=365)


class CITrigger(BaseModel):
    parallel_mode: bool = False
    max_workers: int = Field(default=1, ge=1)


def _token_details(token: CIToken) -> dict:
    return {
        "id": token.id, "name": token.name, "checklist_id": token.checklist_id,
        "expires_at": as_utc(token.expires_at),
        "revoked_at": as_utc(token.revoked_at) if token.revoked_at else None,
    }


@admin_router.get("")
async def list_tokens(checklist_id: str | None = None, db: AsyncSession = Depends(get_db)):
    statement = select(CIToken).order_by(CIToken.created_at.desc())
    if checklist_id:
        statement = statement.where(CIToken.checklist_id == checklist_id)
    rows = await db.scalars(statement)
    return {"items": [_token_details(row) for row in rows]}


@admin_router.post("", status_code=201)
async def create_token(body: TokenRequest, response: Response, db: AsyncSession = Depends(get_db)):
    if await db.get(TestChecklist, body.checklist_id) is None:
        raise HTTPException(status_code=404, detail="找不到測試清單")
    raw = f"autotest_ci_{token_urlsafe(32)}"
    token = CIToken(
        name=body.name, checklist_id=body.checklist_id, token_hash=sha256(raw.encode()).hexdigest(),
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.expires_in_days),
    )
    db.add(token)
    await db.flush()
    response.headers["Cache-Control"] = "no-store"
    return {**_token_details(token), "token": raw}


@admin_router.delete("/{token_id}", status_code=204)
async def revoke_token(token_id: str, db: AsyncSession = Depends(get_db)):
    token = await db.get(CIToken, token_id)
    if token is None:
        raise HTTPException(status_code=404, detail="找不到 CI 憑證")
    if token.revoked_at is None:
        token.revoked_at = datetime.now(timezone.utc)
    return Response(status_code=204)


async def _require_ci_token(
    auth: HTTPAuthorizationCredentials | None = Depends(_bearer), db: AsyncSession = Depends(get_db),
) -> CIToken:
    raw = auth.credentials if auth else ""
    token = None
    if raw.startswith("autotest_ci_") and len(raw) == 55:
        token = await db.scalar(select(CIToken).where(CIToken.token_hash == sha256(raw.encode()).hexdigest()))
    if token is None or token.revoked_at is not None or as_utc(token.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="CI 憑證無效、已撤銷或逾期", headers={"WWW-Authenticate": "Bearer"})
    return token


def _summary(record: ExecutionRecord) -> dict:
    return {
        "execution_id": record.id, "checklist_id": record.checklist_id, "status": record.status,
        "terminal": record.status in TERMINAL_STATUSES, "passed": record.passed_count,
        "failed": record.failed_count, "total": record.total_count,
        "report_url": f"/results/{record.id}",
        "junit_url": f"/api/v1/ci/executions/{record.id}/junit.xml",
        "reconciliation_status": record.reconciliation.get("status") if record.reconciliation else None,
    }


@router.post("/checklists/{checklist_id}/executions", status_code=202)
async def trigger_checklist(
    checklist_id: str, body: CITrigger,
    key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.:/-]{1,128}$")],
    token: CIToken = Depends(_require_ci_token), db: AsyncSession = Depends(get_db),
):
    if token.checklist_id != checklist_id:
        raise HTTPException(status_code=403, detail="憑證無法執行此清單")
    token_id = token.id
    request = select(ExecutionRecord).where(
        ExecutionRecord.ci_token_id == token_id, ExecutionRecord.ci_request_key == key,
    )
    record = await db.scalar(request)
    if record is not None:
        return _summary(record)
    try:
        record = await ExecutionService(db).run_checklist_parallel(
            checklist_id, body.parallel_mode, body.max_workers, ci_token_id=token_id, ci_request_key=key,
        )
    except IntegrityError:
        await db.rollback()
        record = await db.scalar(request)
        if record is None:
            raise
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _summary(record)


async def _own_execution(execution_id: str, token: CIToken, db: AsyncSession) -> ExecutionRecord:
    record = await db.get(ExecutionRecord, execution_id)
    if record is None or record.ci_token_id != token.id or record.checklist_id != token.checklist_id:
        raise HTTPException(status_code=404, detail="找不到執行紀錄")
    return record


@router.get("/executions/{execution_id}")
async def get_ci_execution(execution_id: str, token: CIToken = Depends(_require_ci_token), db: AsyncSession = Depends(get_db)):
    return _summary(await _own_execution(execution_id, token, db))


@router.get("/executions/{execution_id}/junit.xml")
async def get_ci_junit(execution_id: str, token: CIToken = Depends(_require_ci_token), db: AsyncSession = Depends(get_db)):
    record = await _own_execution(execution_id, token, db)
    if record.status not in TERMINAL_STATUSES:
        raise HTTPException(status_code=409, detail="測試仍在執行")
    results = await db.scalars(select(CaseResult).options(joinedload(CaseResult.test_case)).where(
        CaseResult.execution_id == record.id,
    ).order_by(CaseResult.position))
    return Response(render_junit(record, list(results)), media_type="application/xml")
