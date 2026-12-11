"""Create, verify, or restore an offline AutoTest backup."""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


_CHUNK_SIZE = 1024 * 1024
_MAX_MANIFEST_BYTES = 16 * _CHUNK_SIZE
_ROOTS = ("robot_scripts/", "data/media/", "data/execution_reports/")
_DB_ARCHIVE_NAME = "data/autotest.db"
_MANIFEST_NAME = "backup-manifest.json"


def _snapshot(source: Path, destination: Path) -> str:
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as read_db:
        with closing(sqlite3.connect(destination)) as copy_db:
            read_db.backup(copy_db)
            if copy_db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("SQLite 備份完整性檢查失敗")
            revision = copy_db.execute("SELECT version_num FROM alembic_version").fetchone()
            if revision is None:
                raise ValueError("來源資料庫尚未執行 Alembic 遷移")
            return revision[0]


def _copy(source, destination=None) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    while chunk := source.read(_CHUNK_SIZE):
        digest.update(chunk)
        size += len(chunk)
        if destination is not None:
            destination.write(chunk)
    return digest.hexdigest(), size


def _directory_files(directory: Path, root: str):
    for path in sorted(directory.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(directory.resolve()):
            yield path, root + path.relative_to(directory).as_posix()


def create_backup(output: Path, database: Path, directories: list[Path], environment_file: Path | None = None) -> None:
    output = output.resolve()
    if any(output.is_relative_to(directory.resolve()) for directory in directories):
        raise ValueError("備份檔須放在備份來源目錄之外")
    if database.resolve() == output or (environment_file and environment_file.resolve() == output):
        raise ValueError("備份檔不能覆寫來源檔案")
    with TemporaryDirectory() as storage:
        snapshot = Path(storage) / "database.sqlite3"
        revision = _snapshot(database, snapshot)
        entries = []
        with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as handle:
            try:
                with ZipFile(handle, "w", compression=ZIP_DEFLATED, allowZip64=True) as archive:
                    def add(source: Path, name: str) -> None:
                        with source.open("rb") as input_file, archive.open(name, "w", force_zip64=True) as output_file:
                            digest, size = _copy(input_file, output_file)
                        entries.append({"name": name, "sha256": digest, "bytes": size})

                    add(snapshot, _DB_ARCHIVE_NAME)
                    for directory, root in zip(directories, _ROOTS, strict=True):
                        for path, name in _directory_files(directory, root):
                            add(path, name)
                    if environment_file:
                        add(environment_file, ".env")
                    manifest = json.dumps({"format": 1, "schema_revision": revision, "files": entries},
                                          ensure_ascii=False, indent=2).encode()
                    if len(manifest) > _MAX_MANIFEST_BYTES:
                        raise ValueError("備份清單過大")
                    archive.writestr(_MANIFEST_NAME, manifest)
            except BaseException:
                handle.close()
                output.unlink(missing_ok=True)
                raise


def _validate_archive_path(name: str) -> None:
    path = PurePosixPath(name)
    if (not name or path.as_posix() != name or path.is_absolute() or ".." in path.parts
            or any(part.rstrip(" .") != part or PureWindowsPath(part).is_reserved() for part in path.parts)
            or any(character in name for character in ("\\", ":", "\0"))):
        raise ValueError("備份含有無效的檔案路徑")
    if name not in {_DB_ARCHIVE_NAME, ".env"} and not name.startswith(_ROOTS):
        raise ValueError("備份含有不支援的檔案路徑")


def verify_backup(source: Path, restore_to: Path | None = None) -> dict:
    with ZipFile(source) as archive:
        names = archive.namelist()
        name_set = set(names)
        if len(names) != len({name.casefold() for name in name_set}) or _MANIFEST_NAME not in name_set:
            raise ValueError("備份清單遺失或封存檔包含重複路徑")
        if archive.getinfo(_MANIFEST_NAME).file_size > _MAX_MANIFEST_BYTES:
            raise ValueError("備份清單過大")
        manifest = json.loads(archive.read(_MANIFEST_NAME))
        if not isinstance(manifest, dict) or manifest.get("format") != 1 or not isinstance(manifest.get("files"), list):
            raise ValueError("不支援的備份格式")
        if not isinstance(manifest.get("schema_revision"), str) or not manifest["schema_revision"].isalnum():
            raise ValueError("備份遷移版本無效")
        seen = set()
        for entry in manifest["files"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                raise ValueError("備份清單項目無效")
            name = entry["name"]
            _validate_archive_path(name)
            if name in seen:
                raise ValueError("備份清單有重複路徑")
            seen.add(name)
            if name not in name_set or entry.get("bytes") != archive.getinfo(name).file_size:
                raise ValueError(f"備份大小不符：{name}")
            with archive.open(name) as item:
                if restore_to is None:
                    digest, _ = _copy(item)
                else:
                    target = restore_to.joinpath(*PurePosixPath(name).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        digest, _ = _copy(item, output)
            if digest != entry.get("sha256"):
                raise ValueError(f"備份校驗不符：{name}")
        if _DB_ARCHIVE_NAME not in seen or name_set != seen | {_MANIFEST_NAME}:
            raise ValueError("備份內容與備份清單不一致")
    return manifest


def restore_backup(source: Path, destination: Path) -> dict:
    destination = destination.resolve()
    if destination.exists():
        raise ValueError("還原目的地須為尚未存在的目錄")
    with TemporaryDirectory(dir=destination.parent, prefix="autotest-restore-") as temporary:
        stage = Path(temporary) / "restored"
        stage.mkdir(mode=0o700)
        manifest = verify_backup(source, stage)
        with closing(sqlite3.connect(f"{(stage / _DB_ARCHIVE_NAME).as_uri()}?mode=ro", uri=True)) as database:
            if database.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("還原後的 SQLite 完整性檢查失敗")
            revision = database.execute("SELECT version_num FROM alembic_version").fetchone()
            if not revision or revision[0] != manifest["schema_revision"]:
                raise ValueError("還原後的資料庫遷移版本與備份清單不符")
        if destination.exists():
            raise ValueError("還原目的地已存在")
        stage.rename(destination)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    backup = commands.add_parser("create")
    backup.add_argument("archive", type=Path)
    backup.add_argument("--environment-file", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("archive", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("archive", type=Path)
    restore.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.action == "create":
        from sqlalchemy.engine import make_url
        from src.core.config import get_settings

        settings = get_settings()
        url = make_url(settings.database_url)
        if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
            raise ValueError("備份工具需要檔案型 SQLite 資料庫")
        directories = [Path(settings.robot_scripts_dir), Path(settings.media_root), Path(settings.execution_reports_dir)]
        create_backup(args.archive, Path(url.database), directories, args.environment_file)
        print(f"已建立備份 {args.archive}")
    else:
        manifest = verify_backup(args.archive) if args.action == "verify" else restore_backup(args.archive, args.destination)
        print(f"備份驗證通過，資料庫遷移版本 {manifest['schema_revision']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (BadZipFile, OSError, ValueError, sqlite3.Error) as exc:
        print(f"備份操作失敗：{exc}", file=sys.stderr)
        sys.exit(1)
