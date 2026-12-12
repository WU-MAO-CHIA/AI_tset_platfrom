from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.repositories.system_category_repo import SystemCategoryRepository
from src.services.app_setting_service import AppSettingService


class CaseAIUnavailable(ValueError):
    """The case's system category disallows AI or its local model is unavailable."""


async def resolve_case_model(
    db: AsyncSession, category_name: str | None, requested_model: str | None = None,
) -> str:
    # Cases retain their category name when an administrator archives a category.
    # Keep enforcing its policy for those cases.
    category = await SystemCategoryRepository(db).get_by_name(category_name) if category_name else None
    if category and category.ai_policy == "disabled":
        raise CaseAIUnavailable("此系統別已停用 AI")
    if category and category.ai_policy == "local_only":
        if not category.ollama_model or not get_settings().ollama_base_url:
            raise CaseAIUnavailable("此系統別需要設定私有 Ollama 連線及模型")
        return category.ollama_model
    return requested_model or await AppSettingService(db).get_active_model()
