from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import require_editor_or_above
from src.models.test_case import TestCase
from src.services.db_test_data_service import DBTestDataSource, fetch_variables, resolve_connection


router = APIRouter(
    prefix="/cases", tags=["db-test-data"], dependencies=[Depends(require_editor_or_above)]
)


async def _get_case(case_id: str, db: AsyncSession) -> TestCase:
    case = await db.get(TestCase, case_id)
    if case is None or case.is_deleted:
        raise HTTPException(status_code=404, detail="找不到測試案例")
    return case


@router.get("/{case_id}/db-test-data", response_model=DBTestDataSource | None)
async def get_db_test_data(case_id: str, db: AsyncSession = Depends(get_db)):
    return (await _get_case(case_id, db)).db_test_data


@router.put("/{case_id}/db-test-data", response_model=DBTestDataSource)
async def save_db_test_data(case_id: str, source: DBTestDataSource, db: AsyncSession = Depends(get_db)):
    case = await _get_case(case_id, db)
    await resolve_connection(db, source)
    case.db_test_data = source.model_dump()
    await db.flush()
    return source


@router.delete("/{case_id}/db-test-data", status_code=204)
async def remove_db_test_data(case_id: str, db: AsyncSession = Depends(get_db)):
    case = await _get_case(case_id, db)
    case.db_test_data = None
    await db.flush()
    return Response(status_code=204)


@router.post("/{case_id}/db-test-data/validate")
async def validate_db_test_data(case_id: str, source: DBTestDataSource, db: AsyncSession = Depends(get_db)):
    await _get_case(case_id, db)
    connection_string = await resolve_connection(db, source)
    rows = await fetch_variables(source, connection_string)
    return {"row_count": len(rows)}
