"""One installation is one project. Keep execution defaults separate per Runner."""
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from robot.utils import normalize

from src.repositories.app_setting_repo import AppSettingRepository
from src.services.app_setting_service import AppSettingService

POLICY_KEY = "project_ai_policy"


class AIPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["all", "ollama", "off"]
    text_only: StrictBool
    allowed_models: list[str] = Field(max_length=64)

    @field_validator("allowed_models")
    @classmethod
    def validate_models(cls, models):
        if any(not name or len(name) > 128 or any(c.isspace() for c in name) for name in models):
            raise ValueError("模型 ID 不可為空白或包含空格")
        return list(dict.fromkeys(models))

    def permits(self, model: str) -> bool:
        return (
            self.mode != "off"
            and (self.mode != "ollama" or model.startswith("ollama:"))
            and (not self.allowed_models or model in self.allowed_models)
        )


async def read_policy(db) -> AIPolicy:
    try:
        raw = await AppSettingRepository(db).get_decrypted(POLICY_KEY, strict=True) if db is not None else None
        if raw is None:
            return AIPolicy(mode="all", text_only=False, allowed_models=[])
        return AIPolicy.model_validate_json(raw)
    except ValueError:
        raise HTTPException(503, "AI 資料政策無法讀取，已暫停 AI 請求") from None


async def authorize_ai(db, requested: str | None, *, needs_context=False) -> tuple[str, AIPolicy]:
    policy = await read_policy(db)
    if policy.mode == "off":
        raise HTTPException(403, "管理員已停用 AI 功能")
    model = requested or await AppSettingService(db).get_active_model()
    if not policy.permits(model):
        raise HTTPException(403, "此模型未獲專案 AI 政策允許，請聯絡管理員")
    if needs_context and policy.text_only:
        raise HTTPException(403, "專案 AI 政策僅允許使用本次輸入的文字")
    return model, policy


def variables_key(environment_id: str) -> str:
    return f"rf_variables:{environment_id}"


class EnvironmentVariables(BaseModel):
    model_config = ConfigDict(extra="forbid")
    variables: dict[str, str] = Field(max_length=50)

    @field_validator("variables")
    @classmethod
    def validate_variables(cls, values):
        seen = set()
        for name, value in values.items():
            key = normalize(name, ignore="_")
            if (not name.isascii() or not name.isidentifier() or len(name) > 64 or not key
                    or key in seen or key in {"true", "false", "none", "null", "empty", "space", "curdir",
                                               "execdir", "outputdir", "tempdir"}):
                raise ValueError("請使用不重複的英數底線變數名稱，避開 RF 內建名稱")
            if len(value) > 2048 or "\x00" in value:
                raise ValueError("變數值不得超過 2048 字元或包含空字元")
            seen.add(key)
        return values


async def read_variables(db, environment_id: str) -> dict[str, str]:
    raw = await AppSettingRepository(db).get_decrypted(variables_key(environment_id), strict=True)
    return EnvironmentVariables.model_validate_json(raw).variables if raw is not None else {}
