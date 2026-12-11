import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from httpx import ASGITransport, AsyncClient

from src.core.config import get_settings
from src.main import app
from src.models.checklist_item import ChecklistItem
from src.models.robot_script import RobotScript
from src.models.test_case import TestCase as Case
from src.models.test_checklist import TestChecklist as Checklist
from src.models.test_data import TestData as Data


async def test_robot_package_runs_in_independent_directory(isolated_app, tmp_path, admin_headers):
    scripts_dir = Path(get_settings().robot_scripts_dir)
    scripts_dir.mkdir()
    (scripts_dir / "check.resource").write_text(
        "*** Keywords ***\nVerify Input\n    Should Be Equal    ${ACCOUNT}    synthetic\n", encoding="utf-8",
    )
    (scripts_dir / "credentials.json").write_text('{"ACCOUNT":"private-db-value"}', encoding="utf-8")
    code = (
        "*** Settings ***\nResource    ${CURDIR}/check.resource\n"
        "*** Test Cases ***\nCheck input\n    Verify Input\n"
    )
    async with isolated_app() as session:
        checklist = Checklist(name="Transfer", created_by="admin")
        case = Case(case_number="PKG-001", name="Portable check", main_steps="Compare", created_by="admin")
        session.add_all([checklist, case])
        await session.flush()
        session.add_all([
            ChecklistItem(checklist_id=checklist.id, test_case_id=case.id, position=0),
            RobotScript(test_case_id=case.id, rf_code=code),
            Data(test_case_id=case.id, field_name="Account", rf_variable="${ACCOUNT}", field_value="private-db-value"),
        ])
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        endpoint = f"/api/v1/checklists/{checklist.id}/robot-package"
        assert (await client.get(endpoint)).status_code == 401
        response = await client.get(endpoint, headers=admin_headers)
    assert response.status_code == 200, response.text
    extract = tmp_path / "portable"
    with ZipFile(BytesIO(response.content)) as archive:
        assert "robot_scripts/check.resource" in archive.namelist()
        assert all("credentials.json" not in name for name in archive.namelist())
        assert all(b"private-db-value" not in archive.read(name) for name in archive.namelist())
        info = json.loads(archive.read("manifest.json"))
        entry = info["cases"][0]
        assert json.loads(archive.read(entry["variables_template"])) == {"ACCOUNT": ""}
        assert not info["external_imports"]
        archive.extractall(extract)
    local_variables = extract / "local.json"
    local_variables.write_text('{"ACCOUNT":"synthetic"}', encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, "-m", "robot", "--variablefile", str(local_variables), entry["script"]],
        cwd=extract, capture_output=True, text=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
