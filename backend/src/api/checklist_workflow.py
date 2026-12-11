from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from robot.utils import normalize
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import get_current_user, require_editor_or_above
from src.repositories.checklist_repo import ChecklistRepository


router = APIRouter(prefix="/checklists", tags=["checklist-workflow"])
OutputName = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")]
CaseOutputs = Annotated[list[OutputName], Field(max_length=16)]


class WorkflowSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    outputs: dict[str, CaseOutputs] = Field(default_factory=dict, max_length=500)

    @model_validator(mode="after")
    def validate_output_names(self):
        names = [normalize(name, ignore="_") for outputs in self.outputs.values() for name in outputs]
        if len(names) != len(set(names)):
            raise ValueError("每個流程變數只能由一個階段輸出")
        return self


async def _get_checklist(db: AsyncSession, checklist_id: str):
    checklist = await ChecklistRepository(db).get_with_items(checklist_id)
    if checklist is None:
        raise HTTPException(status_code=404, detail="找不到測試清單")
    return checklist


@router.get("/{checklist_id}/workflow", response_model=WorkflowSettings, dependencies=[Depends(get_current_user)])
async def get_workflow(checklist_id: str, db: AsyncSession = Depends(get_db)):
    checklist = await _get_checklist(db, checklist_id)
    return {"enabled": checklist.workflow_outputs is not None, "outputs": checklist.workflow_outputs or {}}


@router.put("/{checklist_id}/workflow", response_model=WorkflowSettings, dependencies=[Depends(require_editor_or_above)])
async def save_workflow(checklist_id: str, body: WorkflowSettings, db: AsyncSession = Depends(get_db)):
    checklist = await _get_checklist(db, checklist_id)
    if not body.enabled:
        checklist.workflow_outputs = None
        return {"enabled": False, "outputs": {}}
    case_ids = {item.test_case_id for item in checklist.items}
    if not case_ids or body.outputs.keys() - case_ids:
        raise HTTPException(status_code=422, detail="請為清單中的案例設定流程階段")
    checklist.workflow_outputs = {case_id: output_names for case_id, output_names in body.outputs.items() if output_names}
    await db.flush()
    return {"enabled": True, "outputs": checklist.workflow_outputs}
