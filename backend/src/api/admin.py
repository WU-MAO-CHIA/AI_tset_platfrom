from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas import DeletedResponse
from src.core.database import get_db
from src.core.dependencies import require_admin
from src.services.user_service import UserService
from src.services.system_category_service import SystemCategoryService
from src.services.app_setting_service import AppSettingService

router = APIRouter(prefix="/admin", tags=["admin"])


# ──────────────────────────── 帳號管理 ────────────────────────────

class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "viewer"

    @field_validator("username")
    @classmethod
    def _validate_username(cls, v: str) -> str:
        if not v or not v.strip() or len(v.strip()) > 64:
            raise ValueError("無效的使用者名稱")
        return v.strip()

    @field_validator("password")
    @classmethod
    def _validate_password(cls, v: str) -> str:
        if len(v) < 8 or len(v) > 128:
            raise ValueError("密碼長度需為 8-128 字元")
        return v

    @field_validator("role")
    @classmethod
    def _validate_role(cls, v: str) -> str:
        if v not in ("admin", "editor", "viewer"):
            raise ValueError("無效的角色")
        return v


class UpdateUserRequest(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    new_password: str | None = None

    @field_validator("role")
    @classmethod
    def _validate_role(cls, v: str | None) -> str | None:
        if v is not None and v not in ("admin", "editor", "viewer"):
            raise ValueError("無效的角色")
        return v

    @field_validator("new_password")
    @classmethod
    def _validate_new_password(cls, v: str | None) -> str | None:
        if v is not None and (len(v) < 8 or len(v) > 128):
            raise ValueError("密碼長度需為 8-128 字元")
        return v


class UserResponse(BaseModel):
    id: str
    username: str
    role: str
    is_active: bool
    created_at: str


class CreateUserResponse(BaseModel):
    id: str
    username: str
    role: str


class UpdatedResponse(BaseModel):
    updated: bool


@router.get("/users", response_model=list[UserResponse], dependencies=[Depends(require_admin)])
async def list_users(db: AsyncSession = Depends(get_db)):
    svc = UserService(db)
    users = await svc.list_all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "role": u.role,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat(),
        }
        for u in users
    ]


@router.post("/users", status_code=201, response_model=CreateUserResponse, dependencies=[Depends(require_admin)])
async def create_user(body: CreateUserRequest, db: AsyncSession = Depends(get_db)):
    svc = UserService(db)
    user = await svc.create(body.username, body.password, body.role)
    await db.commit()
    return {"id": user.id, "username": user.username, "role": user.role}


@router.put("/users/{user_id}", response_model=UpdatedResponse, dependencies=[Depends(require_admin)])
async def update_user(
    user_id: str,
    body: UpdateUserRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    svc = UserService(db)
    if body.role is not None:
        await svc.update_role(user_id, body.role)
    if body.is_active is not None:
        await svc.set_active(user_id, body.is_active)
    if body.new_password is not None:
        await svc.reset_password(user_id, body.new_password)
    await db.commit()
    return {"updated": True}


@router.delete("/users/{user_id}", response_model=DeletedResponse, dependencies=[Depends(require_admin)])
async def delete_user(
    user_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    svc = UserService(db)
    await svc.delete(user_id, current_user.id)
    await db.commit()
    return {"deleted": True}


# ──────────────────────────── 系統別管理 ────────────────────────────

class CreateCategoryRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        if not v.strip() or len(v.strip()) > 100:
            raise ValueError("系統別名稱需為 1-100 字元")
        return v.strip()


class RenameCategoryRequest(CreateCategoryRequest):
    pass


class SystemCategoryResponse(BaseModel):
    id: str
    name: str


class SystemCategoryListItem(SystemCategoryResponse):
    created_at: str
    ai_policy: str
    ollama_model: str | None = None


class DeleteCategoryResponse(BaseModel):
    deleted: bool
    affected_case_count: int


class CategoryAIPolicyRequest(BaseModel):
    ai_policy: Literal["inherit", "local_only", "disabled"]
    ollama_model: str | None = Field(default=None, max_length=160, pattern=r"^ollama:[A-Za-z0-9][A-Za-z0-9._:/-]*$")


@router.get("/system-categories", response_model=list[SystemCategoryListItem], dependencies=[Depends(require_admin)])
async def list_system_categories(db: AsyncSession = Depends(get_db)):
    svc = SystemCategoryService(db)
    categories = await svc.list()
    return [
        {"id": c.id, "name": c.name, "created_at": c.created_at.isoformat(),
         "ai_policy": c.ai_policy, "ollama_model": c.ollama_model}
        for c in categories
    ]


@router.post("/system-categories", status_code=201, response_model=SystemCategoryResponse, dependencies=[Depends(require_admin)])
async def create_system_category(body: CreateCategoryRequest, db: AsyncSession = Depends(get_db)):
    svc = SystemCategoryService(db)
    category = await svc.create(body.name)
    await db.commit()
    return {"id": category.id, "name": category.name}


@router.put("/system-categories/{category_id}", response_model=SystemCategoryResponse, dependencies=[Depends(require_admin)])
async def rename_system_category(
    category_id: str, body: RenameCategoryRequest, db: AsyncSession = Depends(get_db)
):
    svc = SystemCategoryService(db)
    category = await svc.rename(category_id, body.name)
    await db.commit()
    return {"id": category.id, "name": category.name}


@router.delete("/system-categories/{category_id}", response_model=DeleteCategoryResponse, dependencies=[Depends(require_admin)])
async def delete_system_category(category_id: str, db: AsyncSession = Depends(get_db)):
    svc = SystemCategoryService(db)
    result = await svc.delete(category_id)
    await db.commit()
    return result


@router.put("/system-categories/{category_id}/ai-policy", dependencies=[Depends(require_admin)])
async def update_category_ai_policy(
    category_id: str, body: CategoryAIPolicyRequest, db: AsyncSession = Depends(get_db),
):
    from src.repositories.system_category_repo import SystemCategoryRepository

    category = await SystemCategoryRepository(db).get(category_id)
    if category is None or category.is_deleted:
        raise HTTPException(status_code=404, detail="系統別不存在")
    if body.ai_policy == "local_only" and not body.ollama_model:
        raise HTTPException(status_code=422, detail="請指定 ollama: 開頭的模型 ID")
    category.ai_policy = body.ai_policy
    category.ollama_model = body.ollama_model if body.ai_policy == "local_only" else None
    return {"ai_policy": category.ai_policy, "ollama_model": category.ollama_model}


# ──────────────────────────── LLM API Key 管理 ────────────────────────────

# LLM 金鑰與預設模型一律由 .env 配置，後台僅唯讀遮罩顯示（FR-027）。

class LlmKeyStatusResponse(BaseModel):
    anthropic_key_set: bool
    anthropic_key_masked: str
    openai_key_set: bool
    openai_key_masked: str
    ollama_base_url: str
    ollama_configured: bool


class ModelResponse(BaseModel):
    model: str


@router.get("/llm-keys", response_model=LlmKeyStatusResponse, dependencies=[Depends(require_admin)])
async def get_llm_key_status():
    return AppSettingService().get_llm_keys()


@router.get("/llm-default-model", response_model=ModelResponse, dependencies=[Depends(require_admin)])
async def get_default_model():
    return {"model": AppSettingService().get_default_model()}


# ─── 目前啟用模型（可切換，存 DB，即時生效；FR-027 / Phase 24）───

class SetActiveModelRequest(BaseModel):
    model: str


@router.get("/active-model", response_model=ModelResponse, dependencies=[Depends(require_admin)])
async def get_active_model(db: AsyncSession = Depends(get_db)):
    return {"model": await AppSettingService(db).get_active_model()}


@router.put("/active-model", response_model=ModelResponse, dependencies=[Depends(require_admin)])
async def set_active_model(body: SetActiveModelRequest, db: AsyncSession = Depends(get_db)):
    await AppSettingService(db).set_active_model(body.model)
    await db.commit()
    return {"model": body.model}
