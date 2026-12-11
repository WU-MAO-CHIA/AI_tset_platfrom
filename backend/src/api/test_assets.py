import re
from pathlib import PureWindowsPath
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator
from robot.utils import normalize
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import get_current_user, require_admin, require_editor_or_above
from src.models.test_assets import EnvironmentProfile, SharedResource
from src.services.test_assets import decode_profile, encode_profile


router = APIRouter(tags=["test-assets"])
_LIMIT_BYTES = 64 * 1024
_MAX_RESOURCES = 100
_RESOURCE_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,79}\.resource$")
ProfileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
VariableName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]


class Variable(BaseModel):
    secret: bool = False
    value: SecretStr | None = Field(default=None, max_length=4096)


class ProfileInput(BaseModel):
    name: ProfileName
    variables: dict[VariableName, Variable] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def unique_variables(self):
        if len({normalize(name, ignore="_") for name in self.variables}) != len(self.variables):
            raise ValueError("Robot Framework 變數名稱不得重複")
        return self


class ResourceInput(BaseModel):
    content: str = Field(min_length=1, max_length=_LIMIT_BYTES)


def _profile(row: EnvironmentProfile, include_variables: bool) -> dict:
    summary = {"id": row.id, "name": row.name}
    if include_variables:
        summary["variables"] = {
            name: {"secret": item["secret"], "value": None if item["secret"] else item["value"]}
            for name, item in decode_profile(row.encrypted_variables).items()
        }
    return summary


def _profile_values(body: ProfileInput, saved: dict) -> dict:
    values = {}
    for name, item in body.variables.items():
        if item.value is not None:
            value = item.value.get_secret_value()
        elif item.secret and saved.get(name, {}).get("secret") is True:
            value = saved[name]["value"]
        else:
            raise HTTPException(status_code=422, detail=f"請提供變數 {name} 的值")
        values[name] = {"secret": item.secret, "value": value}
    return values


async def _flush_profile(db: AsyncSession) -> None:
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="此變數集名稱已被使用") from exc


@router.get("/environment-profiles")
async def list_profiles(db: AsyncSession = Depends(get_db), user=Depends(get_current_user)):
    rows = await db.scalars(select(EnvironmentProfile).order_by(EnvironmentProfile.name))
    return {"items": [_profile(row, user.role == "admin") for row in rows]}


@router.post("/environment-profiles", status_code=201, dependencies=[Depends(require_admin)])
async def create_profile(body: ProfileInput, db: AsyncSession = Depends(get_db)):
    row = EnvironmentProfile(name=body.name, encrypted_variables=encode_profile(_profile_values(body, {})))
    db.add(row)
    await _flush_profile(db)
    return _profile(row, True)


@router.put("/environment-profiles/{profile_id}", dependencies=[Depends(require_admin)])
async def update_profile(profile_id: str, body: ProfileInput, db: AsyncSession = Depends(get_db)):
    row = await db.get(EnvironmentProfile, profile_id)
    if row is None:
        raise HTTPException(status_code=404, detail="找不到變數集")
    row.name = body.name
    row.encrypted_variables = encode_profile(_profile_values(body, decode_profile(row.encrypted_variables)))
    await _flush_profile(db)
    return _profile(row, True)


@router.delete("/environment-profiles/{profile_id}", status_code=204, dependencies=[Depends(require_admin)])
async def delete_profile(profile_id: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(EnvironmentProfile, profile_id)
    if row is None:
        raise HTTPException(status_code=404, detail="找不到變數集")
    await db.delete(row)
    return Response(status_code=204)


@router.get("/shared-resources", dependencies=[Depends(require_editor_or_above)])
async def list_resources(db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(SharedResource).order_by(SharedResource.name))
    return {"items": [{"name": row.name, "content": row.content, "saved_by": row.saved_by} for row in rows]}


@router.put("/shared-resources/{name}")
async def save_resource(name: str, body: ResourceInput, db: AsyncSession = Depends(get_db),
                        user=Depends(require_editor_or_above)):
    if not _RESOURCE_NAME.fullmatch(name) or PureWindowsPath(name).is_reserved() or len(body.content.encode()) > _LIMIT_BYTES:
        raise HTTPException(status_code=422, detail="請使用小寫檔名及 .resource 副檔名，檔案最多 64 KiB")
    row = await db.get(SharedResource, name)
    if row is None:
        if await db.scalar(select(func.count()).select_from(SharedResource)) >= _MAX_RESOURCES:
            raise HTTPException(status_code=409, detail="共用資源已達 100 個")
        db.add(SharedResource(name=name, content=body.content, saved_by=user.username))
    else:
        row.content = body.content
        row.saved_by = user.username
    return {"name": name, "content": body.content, "saved_by": user.username}


@router.delete("/shared-resources/{name}", status_code=204, dependencies=[Depends(require_editor_or_above)])
async def delete_resource(name: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(SharedResource, name)
    if row is None:
        raise HTTPException(status_code=404, detail="找不到共用資源")
    await db.delete(row)
    return Response(status_code=204)
