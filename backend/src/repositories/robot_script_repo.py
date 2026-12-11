from hashlib import sha256
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.robot_script import RobotScript
from src.models.robot_script_revision import RobotScriptRevision
from src.models.base import generate_uuid
from .base import BaseRepository


def script_digest(rf_code: str | None) -> str | None:
    return sha256(rf_code.encode()).hexdigest() if rf_code is not None else None


class ScriptConflict(ValueError):
    """The saved script changed after a review started."""


class RobotScriptRepository(BaseRepository[RobotScript]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    async def get(self, id: str) -> Optional[RobotScript]:
        result = await self.session.execute(select(RobotScript).where(RobotScript.id == id))
        return result.scalar_one_or_none()

    async def create(self, **kwargs) -> RobotScript:
        record = RobotScript(id=generate_uuid(), **kwargs)
        self.session.add(record)
        await self.session.flush()
        await self.session.refresh(record)
        return record

    async def update(self, id: str, **kwargs) -> Optional[RobotScript]:
        record = await self.get(id)
        if record is None:
            return None
        for key, value in kwargs.items():
            setattr(record, key, value)
        await self.session.flush()
        return record

    async def delete(self, id: str) -> bool:
        record = await self.get(id)
        if record is None:
            return False
        await self.session.delete(record)
        await self.session.flush()
        return True

    async def get_by_case_id(self, test_case_id: str) -> Optional[RobotScript]:
        result = await self.session.execute(
            select(RobotScript).where(RobotScript.test_case_id == test_case_id)
        )
        return result.scalar_one_or_none()

    async def upsert(
        self, test_case_id: str, rf_code: str, saved_by: Optional[str] = None, *,
        action: str = "generated", expected_digest: str | None = None, check_digest: bool = False,
    ) -> RobotScript:
        existing = await self.get_by_case_id(test_case_id)
        previous_code = existing.rf_code if existing else None
        if check_digest and script_digest(previous_code) != expected_digest:
            raise ScriptConflict("腳本已更新，請重新載入差異後再套用")
        if check_digest and existing and previous_code != rf_code:
            changed = await self.session.execute(update(RobotScript).where(
                RobotScript.id == existing.id, RobotScript.rf_code == previous_code,
            ).values(rf_code=rf_code, saved_by=saved_by))
            if not changed.rowcount:
                raise ScriptConflict("腳本已更新，請重新載入差異後再套用")
        if previous_code != rf_code:
            self.session.add(RobotScriptRevision(test_case_id=test_case_id, rf_code=rf_code,
                                                saved_by=saved_by, action=action))
        if existing:
            existing.rf_code = rf_code
            if saved_by is not None:
                existing.saved_by = saved_by
            await self.session.flush()
            await self.session.refresh(existing)
            return existing
        record = RobotScript(
            id=generate_uuid(),
            test_case_id=test_case_id,
            rf_code=rf_code,
            saved_by=saved_by,
        )
        self.session.add(record)
        await self.session.flush()
        await self.session.refresh(record)
        return record

    async def list_revisions(self, case_id: str, before: int | None = None) -> list[RobotScriptRevision]:
        query = select(RobotScriptRevision).where(RobotScriptRevision.test_case_id == case_id)
        if before is not None:
            query = query.where(RobotScriptRevision.id < before)
        return list(await self.session.scalars(query.order_by(RobotScriptRevision.id.desc()).limit(51)))

    async def get_revision(self, case_id: str, revision_id: int) -> RobotScriptRevision | None:
        return await self.session.scalar(select(RobotScriptRevision).where(
            RobotScriptRevision.test_case_id == case_id, RobotScriptRevision.id == revision_id,
        ))

    async def delete_by_case_id(self, test_case_id: str, saved_by: Optional[str] = None) -> bool:
        existing = await self.get_by_case_id(test_case_id)
        if existing is None:
            return False
        self.session.add(RobotScriptRevision(test_case_id=test_case_id, saved_by=saved_by, action="deleted"))
        await self.session.delete(existing)
        await self.session.flush()
        return True
