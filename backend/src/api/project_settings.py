from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import require_admin
from src.models.runner_environment import BUILTIN_ENVIRONMENT_ID
from src.repositories.app_setting_repo import AppSettingRepository
from src.services.project_settings import (
    AIPolicy, EnvironmentVariables, POLICY_KEY, read_policy, read_variables, variables_key,
)
from src.services.quality_service import quality_report
from src.services.runner_environment_service import RunnerEnvironmentService

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/quality")
async def quality(days: int = 30, source: Literal["all", "checklist", "trial"] = "all",
                  db: AsyncSession = Depends(get_db)):
    if days not in (7, 30, 90):
        raise HTTPException(422, "分析期間可選 7、30 或 90 天")
    return await quality_report(db, days, source)


@router.get("/ai-policy")
async def policy(db: AsyncSession = Depends(get_db)) -> AIPolicy:
    return await read_policy(db)


@router.put("/ai-policy")
async def save_policy(body: AIPolicy, db: AsyncSession = Depends(get_db)) -> AIPolicy:
    await AppSettingRepository(db).set(POLICY_KEY, body.model_dump_json())
    await db.commit()
    return body


async def require_environment(environment_id: str, db: AsyncSession = Depends(get_db)):
    if environment_id != BUILTIN_ENVIRONMENT_ID and not await RunnerEnvironmentService(db).get_row(environment_id):
        raise HTTPException(404, "找不到執行環境")
    return environment_id


@router.get("/runner-variables/{environment_id}")
async def variables(key: str = Depends(require_environment), db: AsyncSession = Depends(get_db)):
    try:
        return {"variables": await read_variables(db, key)}
    except ValueError:
        raise HTTPException(503, "環境變數無法讀取，請檢查加密設定") from None


@router.put("/runner-variables/{environment_id}")
async def save_variables(body: EnvironmentVariables, key: str = Depends(require_environment),
                         db: AsyncSession = Depends(get_db)) -> EnvironmentVariables:
    await AppSettingRepository(db).set(variables_key(key), body.model_dump_json())
    await db.commit()
    return body
