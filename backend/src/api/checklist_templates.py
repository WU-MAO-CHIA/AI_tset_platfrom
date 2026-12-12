from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import require_editor_or_above
from src.models.runner_environment import BUILTIN_ENVIRONMENT_ID
from src.models.test_data import TestData
from src.repositories.robot_script_repo import RobotScriptRepository
from src.repositories.test_case_repo import TestCaseRepository
from src.services.case_service import CaseService
from src.services.checklist_service import ChecklistService
from src.services.checklist_templates import TEMPLATES
from src.services.runner_environment_service import RunnerEnvironmentService


router = APIRouter(prefix="/checklist-templates", tags=["checklist-templates"], dependencies=[Depends(require_editor_or_above)])


class TemplateRequest(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    linux_environment_id: str | None = None
    windows_environment_id: str | None = None


@router.get("")
async def list_checklist_templates():
    return {"items": [{
        "id": template_id, "name": item.name, "description": item.description,
        "requires_windows": item.requires_windows,
        "stages": [{"name": stage.name, "kind": stage.kind, "variables": stage.variables} for stage in item.stages],
    } for template_id, item in TEMPLATES.items()]}


@router.post("/{template_id}/instantiate", status_code=201)
async def instantiate_template(template_id: str, body: TemplateRequest, db: AsyncSession = Depends(get_db),
                               user=Depends(require_editor_or_above)):
    template = TEMPLATES.get(template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="找不到驗收範本")
    linux_id = body.linux_environment_id or BUILTIN_ENVIRONMENT_ID
    windows_id = body.windows_environment_id
    service = RunnerEnvironmentService(db)
    try:
        await service.require_kind(linux_id, "linux")
        if template.requires_windows:
            if not windows_id:
                raise ValueError("請選擇 Windows Runner")
            await service.require_kind(windows_id, "windows")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cases = CaseService(TestCaseRepository(db))
    scripts = RobotScriptRepository(db)
    case_ids = []
    outputs = {}
    for stage in template.stages:
        case = await cases.create(
            name=stage.name, main_steps=stage.instructions, created_by=user.username, tags=[template_id],
        )
        case.runner_environment_id = windows_id if stage.kind == "windows" else linux_id
        await scripts.upsert(case.id, stage.script, user.username, action="template")
        db.add_all([
            TestData(test_case_id=case.id, field_name=name, rf_variable=name, row_index=index)
            for index, name in enumerate(stage.variables)
        ])
        case_ids.append(case.id)
        if stage.outputs:
            outputs[case.id] = list(stage.outputs)
    checklist = await ChecklistService(db).create(body.name, user.username, case_ids, template.description)
    if outputs:
        checklist.workflow_outputs = outputs
        checklist.workflow_reconciliation = template.reconciliation
    await db.flush()
    return {"id": checklist.id, "case_ids": case_ids}
