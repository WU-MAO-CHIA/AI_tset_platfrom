"""Back up the selected Compose project, or restore into an empty deployment."""
import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
from tempfile import TemporaryDirectory


def compose(*args, **kwargs):
    return subprocess.run(["docker", "compose", *args], check=True, **kwargs)


def postgres(command, **kwargs):
    return compose("exec", "-T", "postgres", "sh", "-ec", command, **kwargs)


def manifest(folder):
    lines = []
    for name in ("postgres.dump", "files.tar.gz"):
        with (folder / name).open("rb") as stream:
            lines.append(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {name}\n")
    return "".join(lines)


def validate(folder):
    if manifest(folder) != (folder / "SHA256SUMS").read_text():
        raise ValueError("備份校驗失敗")
    with (folder / "postgres.dump").open("rb") as stream:
        postgres("pg_restore --list", stdin=stream, stdout=subprocess.DEVNULL)
    roots = set()
    with tarfile.open(folder / "files.tar.gz", "r|gz") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            if (not path.parts or path.parts[0] not in {"data", "robot_scripts"}
                    or ".." in path.parts or not (member.isdir() or member.isfile())):
                raise ValueError("備份包含不支援的檔案或路徑")
            if len(path.parts) == 1 and member.isdir():
                roots.add(member.name.rstrip("/"))
    if roots != {"data", "robot_scripts"}:
        raise ValueError("缺少必要的資料目錄")


def backup(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    snapshot = root / f"autotest-{stamp}"
    with TemporaryDirectory(dir=root) as temp:
        folder = Path(temp)
        with (folder / "postgres.dump").open("xb") as stream:
            postgres('pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"', stdout=stream)
        with (folder / "files.tar.gz").open("xb") as stream:
            compose("exec", "-T", "backend", "tar", "--hard-dereference", "--exclude=autotest.db*",
                    "-czf", "-", "data", "robot_scripts", stdout=stream)
        (folder / "SHA256SUMS").write_text(manifest(folder))
        validate(folder)
        folder.rename(snapshot)
    return snapshot


def restore(folder):
    validate(folder)
    running = compose("ps", "--status", "running", "--services", stdout=subprocess.PIPE, text=True)
    if set(running.stdout.split()) != {"postgres"}:
        raise RuntimeError("還原前應只啟動目標 PostgreSQL")
    query = "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace"
    result = postgres('psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                      input=query, stdout=subprocess.PIPE, text=True)
    if result.stdout.strip() != "0":
        raise FileExistsError("拒絕覆寫非空資料庫")
    # Use the backend's app UID for both volumes. No application startup or migrations.
    with (folder / "files.tar.gz").open("rb") as stream:
        compose("run", "--rm", "-T", "--no-deps", "backend", "sh", "-ec", """
            existing=$(find data robot_scripts -mindepth 1 ! -type d -print -quit)
            if [ -n "$existing" ]; then echo '拒絕覆寫既有檔案' >&2; exit 1; fi
            exec tar --no-same-owner --keep-old-files -xzf -
        """, stdin=stream)
    with (folder / "postgres.dump").open("rb") as stream:
        postgres('pg_restore --single-transaction --no-owner --no-privileges '
                 '-U "$POSTGRES_USER" -d "$POSTGRES_DB"', stdin=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "verify", "restore"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.operation == "backup":
        print(backup(args.path))
    elif args.operation == "verify":
        validate(args.path)
    else:
        restore(args.path)
