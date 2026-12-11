import asyncio
from pathlib import Path
from tempfile import TemporaryFile
from urllib.parse import urlsplit

from src.core.config import get_settings
from src.services.execution_service import ExecutionService
from src.services.runner_environment_service import RunnerTarget, check_health


def _report_directory_writable(directory: str) -> bool:
    try:
        with TemporaryFile(dir=Path(directory)) as probe:
            probe.write(b"autotest")
            probe.flush()
    except OSError:
        return False
    return True


async def inspect_deployment(target: RunnerTarget) -> dict:
    settings = get_settings()
    health, reports_writable = await asyncio.gather(
        check_health(target), asyncio.to_thread(_report_directory_writable, settings.execution_reports_dir),
    )
    status = health["status"]
    compatible = status == "local" or (
        health.get("platform") == target.kind and health.get("case_variables") is True
    )
    return {
        "runner_status": status,
        "runner_compatible": compatible,
        "reports_writable": reports_writable,
        "target_configured": bool(settings.deployment_smoke_url),
        "ready": status in {"online", "local"} and compatible and reports_writable,
    }


async def run_deployment_smoke(target: RunnerTarget) -> dict:
    """Run a fixed, side-effect-free suite on the selected Runner."""
    readiness = await inspect_deployment(target)
    if not readiness["ready"]:
        return {**readiness, "smoke_status": "blocked"}

    suite = "*** Test Cases ***\nRobot Framework 啟動\n    Should Be Equal    ready    ready\n"
    variables = None
    url = get_settings().deployment_smoke_url
    if url:
        # Verify TCP reachability from the Runner. The smoke performs no application requests.
        endpoint = urlsplit(url)
        variables = {
            "SMOKE_HOST": endpoint.hostname,
            "SMOKE_PORT": str(endpoint.port or (443 if endpoint.scheme == "https" else 80)),
        }
        suite += (
            "受測端點 TCP 連線\n"
            "    ${connection}=    Evaluate    socket.create_connection(($SMOKE_HOST, int($SMOKE_PORT)), timeout=5)    modules=socket\n"
            "    Call Method    ${connection}    close\n"
        )

    try:
        result = await asyncio.wait_for(ExecutionService._run_single_case_with_timeout(
            case_id="deployment-smoke", robot_code=suite, timeout_sec=15,
            target=target, variables=variables,
        ), timeout=45)
        smoke_status = result["status"]
    except asyncio.TimeoutError:
        smoke_status = "timeout"
    except Exception:
        smoke_status = "error"
    return {**readiness, "smoke_status": smoke_status}
