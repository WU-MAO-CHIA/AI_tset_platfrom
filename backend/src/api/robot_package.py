import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import get_db
from src.core.dependencies import require_editor_or_above
from src.core.path_utils import safe_join
from src.models.robot_script import RobotScript
from src.repositories.checklist_repo import ChecklistRepository
from src.services.execution_service import MAX_RF_CODE_BYTES, _normalize_rf_var_name
from src.services.robot_package import PackageCase, RobotPackage
from src.services.runner_environment_service import RunnerEnvironmentService
from src.services.test_assets import resource_contents


router = APIRouter(prefix="/checklists", tags=["robot-package"], dependencies=[Depends(require_editor_or_above)])


def _disk_script(directory: Path, case_number: str) -> str | None:
    try:
        with safe_join(directory, f"{case_number}.robot").open("rb") as file:
            data = file.read(MAX_RF_CODE_BYTES + 1)
        if len(data) <= MAX_RF_CODE_BYTES:
            return data.decode("utf-8")
    except (OSError, ValueError):
        return None
    return None


@router.get("/{checklist_id}/robot-package", response_class=Response)
async def download_robot_package(checklist_id: str, db: AsyncSession = Depends(get_db)):
    checklist = await ChecklistRepository(db).get_with_items(checklist_id)
    if checklist is None:
        raise HTTPException(status_code=404, detail="找不到測試清單")
    cases = [item.test_case for item in checklist.items if item.test_case and not item.test_case.is_deleted]
    scripts = await db.scalars(select(RobotScript).where(RobotScript.test_case_id.in_([case.id for case in cases])))
    codes = {script.test_case_id: script.rf_code for script in scripts if script.rf_code and script.rf_code.strip()}
    kinds = await RunnerEnvironmentService(db).kinds({case.runner_environment_id for case in cases if case.runner_environment_id})
    scripts_dir = Path(get_settings().robot_scripts_dir)
    package_cases = []
    for case in cases:
        names = {
            _normalize_rf_var_name(item.rf_variable or item.field_name) for item in case.test_data
        }
        if case.db_test_data:
            names.update(case.db_test_data.get("column_variables", {}).values())
        code = codes.get(case.id) or await asyncio.to_thread(_disk_script, scripts_dir, case.case_number)
        package_cases.append(PackageCase(
            case.case_number, case.name, case.version, kinds.get(case.runner_environment_id, "linux"),
            code, tuple(sorted(name for name in names if name)),
        ))
    try:
        resources = await resource_contents(db)
        content = await asyncio.to_thread(RobotPackage(scripts_dir, resources).build, checklist.name, package_cases)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(content, media_type="application/zip", headers={
        "Cache-Control": "no-store", "Content-Disposition": "attachment; filename=robot-test-package.zip",
    })
