from contextlib import closing
from pathlib import Path
from zipfile import ZipFile
import sqlite3

import pytest

from scripts.manage_backup import create_backup, restore_backup, verify_backup


def test_backup_restores_wal_data_and_artifacts_to_new_directory(tmp_path: Path):
    database = tmp_path / "live-test.sqlite"
    directories = [tmp_path / "scripts", tmp_path / "media", tmp_path / "reports"]
    for directory in directories:
        directory.mkdir()
    (directories[0] / "test.robot").write_text("*** Test Cases ***\nCheck\n    Pass\n", encoding="utf-8")
    (directories[1] / "image.png").write_bytes(b"synthetic-image")
    (directories[2] / "report.html").write_text("Test report", encoding="utf-8")
    backup = tmp_path / "backup.zip"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute("INSERT INTO alembic_version VALUES ('f7290a39bdd6')")
        connection.execute("CREATE TABLE examples (name TEXT)")
        connection.execute("INSERT INTO examples VALUES ('after-checkpoint')")
        connection.commit()
        create_backup(backup, database, directories)

    assert verify_backup(backup)["schema_revision"] == "f7290a39bdd6"
    restored = tmp_path / "restored"
    restore_backup(backup, restored)
    with closing(sqlite3.connect(restored / "data" / "autotest.db")) as connection:
        assert connection.execute("SELECT name FROM examples").fetchone() == ("after-checkpoint",)
    assert (restored / "robot_scripts" / "test.robot").is_file()
    assert (restored / "data" / "media" / "image.png").read_bytes() == b"synthetic-image"
    assert (restored / "data" / "execution_reports" / "report.html").read_text() == "Test report"
    with pytest.raises(ValueError, match="尚未存在"):
        restore_backup(backup, restored)

    tampered = tmp_path / "tampered.zip"
    with ZipFile(backup) as original, ZipFile(tampered, "w") as altered:
        for name in original.namelist():
            value = original.read(name)
            altered.writestr(name, b"wrong-image----" if name == "data/media/image.png" else value)
    rejected = tmp_path / "rejected"
    with pytest.raises(ValueError, match="備份校驗不符"):
        restore_backup(tampered, rejected)
    assert not rejected.exists()
