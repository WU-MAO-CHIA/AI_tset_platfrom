"""Exercise the real Compose images and a backup round trip on disposable volumes."""
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import build_opener, ProxyHandler, Request

from backup import backup, compose, postgres, restore, validate

ROOT = Path(__file__).resolve().parents[1]
LOCAL = build_opener(ProxyHandler({}))
UP = ("up", "--wait", "--wait-timeout", "180", "--no-build")
FILES = ("data/media/example.txt", "data/execution_reports/example.txt", "robot_scripts/example.robot")


def api():
    address = compose("port", "frontend", "80", stdout=subprocess.PIPE, text=True).stdout.strip()
    if not address.startswith("127.0.0.1:"):
        raise RuntimeError("Expected loopback binding")
    base = "http://" + address
    with LOCAL.open(base, timeout=10) as response:
        if b'id="app"' not in response.read():
            raise RuntimeError("Missing Vue app")
    headers = {"Content-Type": "application/json"}

    def request(path, data=None):
        payload = json.dumps(data).encode() if data is not None else None
        req = Request(base + "/api/v1/" + path, data=payload, headers=headers)
        with LOCAL.open(req, timeout=15) as response:
            return json.load(response)

    token = request("auth/login", {"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})
    headers["Authorization"] = "Bearer " + token["access_token"]
    return request


def check(request, checklist, case):
    detail = request("checklists/" + checklist["id"])
    if detail["items"][0]["test_case_id"] != case["id"]:
        raise RuntimeError("Unexpected checklist item")
    result = postgres('psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                      input="SELECT version_num FROM alembic_version; SELECT id FROM test_cases;",
                      stdout=subprocess.PIPE, text=True)
    rows = result.stdout.splitlines()
    if len(rows) != 2 or not rows[0] or rows[1] != case["id"]:
        raise RuntimeError("PostgreSQL schema or test case mismatch")


def smoke(temp):
    compose(*UP)
    request = api()
    case = request("cases", {"name": "還原測試", "main_steps": "Open browser", "system_category": "CI"})
    checklist = request("checklists", {"name": "CI", "case_ids": [case["id"]]})
    check(request, checklist, case)
    compose("exec", "-T", "backend", "sh", "-ec",
            'for f do printf "%s" "$f" > "$f"; done', "sh", *FILES)
    snapshot = backup(temp)
    checksums = snapshot / "SHA256SUMS"
    original = checksums.read_bytes()
    checksums.write_bytes(b"invalid")
    try:
        validate(snapshot)
    except ValueError:
        checksums.write_bytes(original)
    else:
        raise RuntimeError("Corrupt backup accepted")
    print("PostgreSQL and backup checks passed", flush=True)

    # Only this random project owns the volumes. Keep its built images for recovery.
    compose("down", "--volumes")
    compose(*UP, "postgres")
    restore(snapshot)
    try:
        restore(snapshot)
    except FileExistsError:
        pass
    else:
        raise RuntimeError("Nonempty database accepted")
    compose(*UP)
    check(api(), checklist, case)
    compose("exec", "-T", "backend", "sh", "-ec",
            'for f do test "$(cat "$f")" = "$f"; done', "sh", *FILES)
    print("Restored API records, media, reports and scripts", flush=True)


def main():
    with TemporaryDirectory() as folder:
        temp = Path(folder)
        override = temp / "ci.yml"
        override.write_text("""services:
  frontend:
    ports: !override ["127.0.0.1::80"]
  backend:
    env_file: !reset []
    environment:
      APP_ENV: prod
      ADMIN_USERNAME: admin
      ADMIN_PASSWORD: ${ADMIN_PASSWORD}
      JWT_SECRET_KEY: ${JWT_SECRET_KEY}
      RUNNER_ENCRYPTION_KEY: ${RUNNER_ENCRYPTION_KEY}
      SCHEDULE_ENABLED: "false"
""")
        os.environ.update(
            COMPOSE_PROJECT_NAME="stacktest" + secrets.token_hex(10),
            COMPOSE_FILE=os.pathsep.join(map(str, [ROOT / "docker-compose.yml", override])),
            COMPOSE_DISABLE_ENV_FILE="1",
        )
        for key in ("POSTGRES_PASSWORD", "RUNNER_TOKEN", "ADMIN_PASSWORD",
                    "JWT_SECRET_KEY", "RUNNER_ENCRYPTION_KEY"):
            os.environ[key] = secrets.token_hex(32)
        compose("config", "--quiet")
        try:
            compose("build")
            smoke(temp)
        finally:
            compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()
