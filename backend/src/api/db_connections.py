from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import get_current_user, require_editor_or_above
from src.models.db_connection import DBConnection
from src.services.db_connect_service import DBConnectionService, seal_db_connection, validate_db_connection

router = APIRouter(prefix="/db-connections", tags=["db-connections"], dependencies=[Depends(get_current_user)])


class DBConnectionCreateRequest(BaseModel):
    name: str
    connection_string: str
    created_by: str
    description: Optional[str] = None


class QueryRequest(BaseModel):
    sql: str


class DBConnectionResponse(BaseModel):
    id: str
    name: str
    created_by: str
    description: Optional[str] = None
    last_test_success: Optional[bool] = None


class DBConnectionListItem(BaseModel):
    id: str
    name: str
    created_by: str
    last_test_success: Optional[bool] = None


class DBConnectionListResponse(BaseModel):
    items: list[DBConnectionListItem]


class ConnectionTestResponse(BaseModel):
    success: bool
    error: Optional[str] = None


class QueryResultResponse(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]  # 欄位依 SQL 而定，不可收斂成固定 schema


@router.post("", status_code=status.HTTP_201_CREATED, response_model=DBConnectionResponse, dependencies=[Depends(require_editor_or_above)])
async def create_connection(body: DBConnectionCreateRequest, db: AsyncSession = Depends(get_db),
                            user=Depends(require_editor_or_above)):
    if not body.name.strip() or len(body.name) > 100:
        raise HTTPException(status_code=422, detail="Invalid name")
    if len(body.connection_string) > 2000:
        raise HTTPException(status_code=422, detail="connection_string too long")
    try:
        url = validate_db_connection(body.connection_string)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if url.get_backend_name() != "sqlite" and user.role != "admin":
        raise HTTPException(status_code=403, detail="遠端測資資料庫須由管理員登記")
    conn = DBConnection(
        name=body.name,
        connection_string=seal_db_connection(body.connection_string),
        created_by=body.created_by,
        description=body.description,
    )
    db.add(conn)
    await db.flush()
    await db.refresh(conn)
    return DBConnectionResponse(
        id=conn.id, name=conn.name, created_by=conn.created_by, description=conn.description
    )


@router.get("", response_model=DBConnectionListResponse)
async def list_connections(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(DBConnection))
    items = result.scalars().all()
    return {
        "items": [
            {"id": c.id, "name": c.name, "created_by": c.created_by, "last_test_success": c.last_test_success}
            for c in items
        ]
    }


@router.post("/{conn_id}/test", response_model=ConnectionTestResponse, dependencies=[Depends(require_editor_or_above)])
async def test_connection(conn_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(DBConnection).where(DBConnection.id == conn_id))
    conn = result.scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})

    service = DBConnectionService()
    test_result = await service.test_connection(conn.connection_string)

    from sqlalchemy.sql import func
    conn.last_tested_at = func.now()
    conn.last_test_success = test_result["success"]
    await db.flush()

    return test_result


@router.post("/{conn_id}/query", response_model=QueryResultResponse, dependencies=[Depends(require_editor_or_above)])
async def execute_query(conn_id: str, body: QueryRequest, db: AsyncSession = Depends(get_db)):
    if len(body.sql) > 20000:
        raise HTTPException(status_code=422, detail="sql too long")
    result = await db.execute(select(DBConnection).where(DBConnection.id == conn_id))
    conn = result.scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})

    service = DBConnectionService()
    try:
        query_result = await service.execute_query(conn.connection_string, body.sql)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"error": "query_error", "message": str(exc)})
    return query_result
