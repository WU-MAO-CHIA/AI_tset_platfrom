import json
from pathlib import Path

from robot.utils import normalize
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.secret_box import SecretDecryptError, decrypt_secret, encrypt_secret
from src.core.config import get_settings
from src.models.test_assets import EnvironmentProfile, SharedResource


def decode_profile(encrypted: str) -> dict[str, dict]:
    try:
        return json.loads(decrypt_secret(encrypted))
    except (SecretDecryptError, ValueError) as exc:
        raise ValueError("受測環境變數無法解密，請檢查部署金鑰") from exc


def encode_profile(variables: dict) -> str:
    return encrypt_secret(json.dumps(variables, ensure_ascii=False))


async def snapshot_profile(db: AsyncSession, profile_id: str | None = None) -> dict | None:
    global_name = get_settings().test_global_profile.strip()
    base = await db.scalar(select(EnvironmentProfile).where(EnvironmentProfile.name == global_name)) if global_name else None
    if global_name and base is None:
        raise ValueError("找不到部署設定的全域變數集")
    selected = await db.get(EnvironmentProfile, profile_id) if profile_id else None
    if profile_id and selected is None:
        raise ValueError("找不到受測環境變數集")
    profile = selected or base
    if not profile:
        return None
    combined = {}
    for row in (base, selected):
        if row is not None:
            for name, item in decode_profile(row.encrypted_variables).items():
                combined[normalize(name, ignore="_")] = (name, item)
    return {"name": profile.name, "variables": encode_profile(dict(combined.values()))}


def profile_variables(profile: dict | None) -> dict[str, str]:
    return {name: item["value"] for name, item in decode_profile(profile["variables"]).items()} if profile else {}


async def resource_contents(db: AsyncSession) -> dict[str, str]:
    return dict((await db.execute(select(SharedResource.name, SharedResource.content))).all())


def write_resources(workdir: str, resources: dict[str, str]) -> None:
    folder = Path(workdir) / "resources"
    folder.mkdir(exist_ok=True)
    for name, content in resources.items():
        (folder / name).write_text(content, encoding="utf-8")
