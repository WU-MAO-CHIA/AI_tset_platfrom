"""Resolve the same built-in RF imports for local runs, remote jobs and ZIP exports."""
import shutil
from pathlib import Path

BUILTINS = Path(__file__).resolve().parents[2] / "libs"
CROSS_SYSTEM_FILES = {"CrossSystem.resource", "ReadOnlySQLite.py", "Acceptance.resource"}


def copy_libraries(scripts_dir: str, workdir: str) -> None:
    source = Path(scripts_dir).resolve().parent / "libs"
    target = Path(workdir) / "libs"
    if source.is_dir():
        shutil.copytree(
            source, target, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.sqlite*", "*.db*"),
        )
    if source != BUILTINS:
        target.mkdir(exist_ok=True)
        for name in CROSS_SYSTEM_FILES:
            shutil.copyfile(BUILTINS / name, target / name)
