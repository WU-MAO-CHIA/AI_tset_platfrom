import json
import posixpath
import re
from dataclasses import dataclass
from importlib.metadata import version
from io import BytesIO, StringIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from zipfile import ZIP_DEFLATED, ZipFile

from robot.api.parsing import ModelVisitor, get_model

from src.core.path_utils import safe_join


_MAX_PACKAGE_BYTES = 20 * 1024 * 1024
_MAX_ASSETS = 1000
_STANDARD_LIBRARIES = {
    "BuiltIn", "Collections", "DateTime", "Dialogs", "OperatingSystem", "Process",
    "Screenshot", "String", "Telnet", "XML",
}
_PACKAGES = {"Browser": "robotframework-browser==20.0.0", "FlaUILibrary": "robotframework-flaui==6.0.0"}


@dataclass(frozen=True)
class PackageCase:
    number: str
    name: str
    version: int
    runner_kind: str
    code: str | None
    variables: tuple[str, ...]


class _Imports(ModelVisitor):
    def __init__(self) -> None:
        self.items: list[tuple[str, str]] = []

    def visit_ResourceImport(self, node) -> None:
        self.items.append(("resource", node.name or ""))

    def visit_LibraryImport(self, node) -> None:
        self.items.append(("library", node.name or ""))

    def visit_VariablesImport(self, node) -> None:
        self.items.append(("variables", node.name or ""))


class RobotPackage:
    def __init__(self, scripts_dir: Path, shared_resources: dict[str, str] | None = None) -> None:
        self._roots = {"robot_scripts": scripts_dir, "libs": scripts_dir.parent / "libs"}
        self._shared_resources = shared_resources or {}
        self._files: dict[str, bytes] = {}
        self._size = 0
        self._external: set[str] = set()
        self._packages: dict[str, set[str]] = {"web": set(), "windows": set()}

    def _add(self, path: str, data: bytes) -> None:
        if path in self._files:
            return
        self._size += len(data)
        if self._size > _MAX_PACKAGE_BYTES or len(self._files) >= _MAX_ASSETS:
            raise ValueError("測試包超過 20 MB 或檔案數量上限")
        self._files[path] = data

    def _asset(self, referrer: str, name: str, suffixes: set[str]) -> tuple[str, bytes] | None:
        name = name.replace("\\", "/").replace("${/}", "/")
        if name.upper().startswith("${CURDIR}/"):
            name = name[len("${CURDIR}/"):]
        if not name or "${" in name or "\0" in name or PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive:
            return None
        archive_path = PurePosixPath(posixpath.normpath(posixpath.join(posixpath.dirname(referrer), name)))
        if len(archive_path.parts) < 2:
            return None
        root, *parts = archive_path.parts
        if root == "resources" and len(parts) == 1 and ".resource" in suffixes:
            content = self._shared_resources.get(archive_path.name)
            return (archive_path.as_posix(), content.encode()) if content is not None else None
        if root not in self._roots or archive_path.suffix.lower() not in suffixes:
            return None
        if root == "libs" and archive_path.name == "CaptchaSolverLibrary.py":
            return None
        try:
            source = safe_join(self._roots[root], *parts)
            if root == "libs" and parts == ["WorkflowOutputLibrary.py"] and not source.is_file():
                source = Path(__file__).resolve().parents[2] / "libs" / parts[0]
            if not source.is_file():
                return None
            with source.open("rb") as file:
                return archive_path.as_posix(), file.read(_MAX_PACKAGE_BYTES + 1)
        except (OSError, ValueError):
            return None

    def _collect_imports(self, script_path: str, code: str, kind: str) -> None:
        checked = {script_path}
        pending = [(script_path, code)]
        while pending:
            referrer, text = pending.pop()
            imports = _Imports()
            imports.visit(get_model(StringIO(text)))
            for import_type, name in imports.items:
                if import_type == "library" and name in _STANDARD_LIBRARIES:
                    continue
                if import_type == "library" and name in _PACKAGES:
                    self._packages[kind].add(name)
                    continue
                asset = None
                if import_type == "resource":
                    asset = self._asset(referrer, name, {".resource", ".robot"})
                elif import_type == "library":
                    asset = self._asset(referrer, name, {".py"})
                if asset is None:
                    self._external.add(f"{referrer} · {import_type} · {name}")
                    continue
                path, data = asset
                self._add(path, data)
                if import_type == "resource" and path not in checked:
                    checked.add(path)
                    pending.append((path, data.decode("utf-8-sig")))

    def build(self, checklist_name: str, cases: list[PackageCase]) -> bytes:
        manifest = {"checklist": checklist_name, "cases": [], "external_imports": [], "cases_without_script": []}
        for position, case in enumerate(cases, 1):
            if not case.code:
                manifest["cases_without_script"].append(case.number)
                continue
            number = re.sub(r"[^A-Za-z0-9_-]+", "-", case.number).strip("-")[:48]
            script = f"robot_scripts/{position:03d}-{number or 'case'}.robot"
            variables = f"variables/{position:03d}.example.json"
            kind = "windows" if case.runner_kind == "windows" else "web"
            self._add(script, case.code.encode())
            self._add(variables, json.dumps(dict.fromkeys(case.variables, ""), ensure_ascii=False, indent=2).encode())
            self._collect_imports(script, case.code, kind)
            manifest["cases"].append({
                "number": case.number, "name": case.name, "version": case.version,
                "script": script, "variables_template": variables, "environment": kind,
            })
        if not manifest["cases"]:
            raise ValueError("清單沒有可匯出的 Robot Framework 腳本")
        manifest["external_imports"] = sorted(self._external)
        for kind, libraries in self._packages.items():
            requirements = [f"robotframework=={version('robotframework')}", *sorted(_PACKAGES[name] for name in libraries)]
            self._add(f"requirements-{kind}.txt", ("\n".join(requirements) + "\n").encode())
        self._add("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode())
        self._add("README.md", _README.encode())
        archive = BytesIO()
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
            for path, data in self._files.items():
                output.writestr(path, data)
        return archive.getvalue()


_README = """# Robot Framework 測試包

1. 查看 manifest.json，確認腳本、執行環境及外部依賴。
2. 建立 Python 虛擬環境，依案例平台安裝 requirements-web.txt 或 requirements-windows.txt。
3. 若安裝 Browser Library，執行 rfbrowser init。
4. 複製相應的 variables/*.example.json 並填入本次執行以原平台設定提供的必要變數。
5. 在本目錄執行 python -m robot --variablefile variables/001.json robot_scripts/001-CASE-001.robot，
   並使用 manifest.json 中的實際檔名。

外部依賴、執行時使用的變數及跨 Runner 階段由執行者提供或編排。
腳本和共用資源以原始內容匯出，交付前請檢查其中硬編碼的資料。
"""
