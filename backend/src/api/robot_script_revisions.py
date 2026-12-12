import asyncio
import os
from difflib import unified_diff
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import get_db
from src.core.dependencies import require_editor_or_above
from src.core.llm_provider import get_provider
from src.core.path_utils import safe_join
from src.models.robot_script_revision import RobotScriptRevision
from src.models.case_result import CaseResult
from src.models.test_case import TestCase
from src.repositories.robot_script_repo import RobotScriptRepository, ScriptConflict, script_digest
from src.services.case_ai_policy import resolve_case_model
from src.services.explore_session_store import create_session, get_session
from src.services.locator_repair import catalog_locators, propose_locator, replace_locator
from src.services.page_explorer_service import PageExplorerService, validate_explore_url


router = APIRouter(prefix="/cases", tags=["robot-script-versions"], dependencies=[Depends(require_editor_or_above)])


class RestoreRevision(BaseModel):
    expected_sha256: str | None = Field(pattern=r"^[0-9a-f]{64}$")


class FailedRepairRun(BaseModel):
    execution_id: str = Field(min_length=1, max_length=36)


class ReexploreRepairRun(FailedRepairRun):
    page_url: str = Field(min_length=1, max_length=2000)


class RepairContext(FailedRepairRun):
    exploration_id: str = Field(min_length=1, max_length=36)


class ApplyRepair(RepairContext, RestoreRevision):
    old_locator: str = Field(min_length=1, max_length=500)
    new_locator: str = Field(min_length=1, max_length=500)


def revision_summary(row: RobotScriptRevision) -> dict:
    return {"id": row.id, "created_at": row.created_at, "saved_by": row.saved_by,
            "action": row.action, "sha256": script_digest(row.rf_code)}


async def _case(session: AsyncSession, case_id: str) -> TestCase:
    case = await session.get(TestCase, case_id)
    if case is None or case.is_deleted:
        raise HTTPException(status_code=404, detail="找不到測試案例")
    return case


async def _revision(repo: RobotScriptRepository, case_id: str, revision_id: int) -> RobotScriptRevision:
    revision = await repo.get_revision(case_id, revision_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="找不到此案例的腳本版本")
    return revision


def sync_script_file(case_number: str, code: str) -> None:
    directory = Path(get_settings().robot_scripts_dir)
    destination = safe_join(directory, f"{case_number}.robot")
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", delete=False, encoding="utf-8", dir=directory) as handle:
            temporary = Path(handle.name)
            handle.write(code)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def diff_script(previous: str | None, proposed: str | None, label: str) -> str:
    return "\n".join(unified_diff(
        (previous or "").splitlines(), (proposed or "").splitlines(),
        fromfile="目前腳本", tofile=label, lineterm="",
    ))


@router.get("/{case_id}/robot-script/revisions")
async def list_revisions(case_id: str, before: int | None = Query(None, ge=1), db: AsyncSession = Depends(get_db)):
    await _case(db, case_id)
    repo = RobotScriptRepository(db)
    rows = await repo.list_revisions(case_id, before)
    page = rows[:50]
    current = await repo.get_by_case_id(case_id)
    return {"items": [revision_summary(row) for row in page],
            "current_sha256": script_digest(current.rf_code) if current else None,
            "next_before": page[-1].id if len(rows) > len(page) else None}


@router.get("/{case_id}/robot-script/revisions/{revision_id}")
async def get_revision(case_id: str, revision_id: int, db: AsyncSession = Depends(get_db)):
    await _case(db, case_id)
    repo = RobotScriptRepository(db)
    row = await _revision(repo, case_id, revision_id)
    current = await repo.get_by_case_id(case_id)
    current_code = current.rf_code if current else None
    diff = await asyncio.to_thread(diff_script, current_code, row.rf_code, f"版本 {revision_id}")
    return {**revision_summary(row), "rf_code": row.rf_code, "current_sha256": script_digest(current_code),
            "diff": diff}


@router.post("/{case_id}/robot-script/revisions/{revision_id}/restore")
async def restore_revision(
    case_id: str, revision_id: int, body: RestoreRevision,
    db: AsyncSession = Depends(get_db), user=Depends(require_editor_or_above),
):
    case = await _case(db, case_id)
    repo = RobotScriptRepository(db)
    row = await _revision(repo, case_id, revision_id)
    if row.rf_code is None:
        raise HTTPException(status_code=409, detail="此版本是刪除紀錄")
    try:
        await repo.upsert(case_id, row.rf_code, user.username, action="restored",
                          expected_digest=body.expected_sha256, check_digest=True)
    except (ScriptConflict, IntegrityError) as exc:
        raise HTTPException(status_code=409, detail="目前腳本已更新，請重新載入差異") from exc
    await asyncio.to_thread(sync_script_file, case.case_number, row.rf_code)
    return {"rf_code": row.rf_code, "sha256": script_digest(row.rf_code)}


async def _failed_script(db: AsyncSession, case_id: str, execution_id: str):
    script = await RobotScriptRepository(db).get_by_case_id(case_id)
    if script is None:
        raise HTTPException(status_code=409, detail="請先儲存腳本")
    digest = script_digest(script.rf_code)
    failure = await db.scalar(select(CaseResult).where(
        CaseResult.execution_id == execution_id, CaseResult.test_case_id == case_id,
        CaseResult.status == "failed", CaseResult.script_sha256 == digest,
    ).limit(1))
    if failure is None:
        raise HTTPException(status_code=409, detail="請先試跑目前儲存的腳本，再選擇失敗執行")
    return script.rf_code, digest, failure.failure_message or ""


async def _repair_context(db: AsyncSession, case_id: str, body: RepairContext):
    candidates = get_session(body.exploration_id)
    if not candidates or candidates.get("case_id") != case_id or not candidates.get("catalog"):
        raise HTTPException(status_code=409, detail="請重新探勘目標頁面並帶入元素目錄")
    code, digest, failure = await _failed_script(db, case_id, body.execution_id)
    return code, digest, failure, catalog_locators(candidates["catalog"])


@router.post("/{case_id}/robot-script/repair-proposal")
async def create_repair_proposal(case_id: str, body: RepairContext, db: AsyncSession = Depends(get_db)):
    case = await _case(db, case_id)
    code, digest, failure, allowed = await _repair_context(db, case_id, body)
    model = await resolve_case_model(db, case.system_category)
    provider = get_provider(model, get_settings())
    try:
        old, new = await propose_locator(provider, code, failure, allowed)
        proposed = replace_locator(code, old, new, allowed)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    diff = await asyncio.to_thread(diff_script, code, proposed, "AI 定位器修補")
    return {"old_locator": old, "new_locator": new, "expected_sha256": digest, "rf_code": proposed, "diff": diff}


@router.post("/{case_id}/robot-script/repair-exploration")
async def explore_for_repair(case_id: str, body: ReexploreRepairRun, db: AsyncSession = Depends(get_db)):
    await _case(db, case_id)
    await _failed_script(db, case_id, body.execution_id)
    try:
        page_url = await asyncio.to_thread(validate_explore_url, body.page_url.strip())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Release the request's read transaction before starting an external browser.
    await db.rollback()
    explorer = PageExplorerService(read_only=True, goto_timeout_ms=12000)
    try:
        await asyncio.wait_for(explorer.start(), timeout=15)
        await explorer.goto(page_url)
        page = await explorer.snapshot()
    except Exception as exc:
        raise HTTPException(status_code=422, detail="無法從指定測試頁面取得元素，請確認網址及頁面探勘服務") from exc
    finally:
        await explorer.close()

    catalog = [{**element, "status": "found"} for element in page["elements"] if element.get("xpath_unique")]
    if not catalog_locators(catalog):
        raise HTTPException(status_code=422, detail="測試頁面沒有可比對的元素定位器")
    snapshot = create_session(case_id, page_url, [])
    snapshot.update(status="done", catalog=catalog)
    return {"exploration_id": snapshot["session_id"]}


@router.post("/{case_id}/robot-script/apply-repair")
async def apply_repair(
    case_id: str, body: ApplyRepair, db: AsyncSession = Depends(get_db), user=Depends(require_editor_or_above),
):
    case = await _case(db, case_id)
    code, digest, _, allowed = await _repair_context(db, case_id, body)
    if digest != body.expected_sha256:
        raise HTTPException(status_code=409, detail="目前腳本已更新，請重新產生修補")
    try:
        proposed = replace_locator(code, body.old_locator, body.new_locator, allowed)
        await RobotScriptRepository(db).upsert(case_id, proposed, user.username, action="repaired",
                                               expected_digest=digest, check_digest=True)
    except ScriptConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await asyncio.to_thread(sync_script_file, case.case_number, proposed)
    return {"rf_code": proposed, "sha256": script_digest(proposed)}
