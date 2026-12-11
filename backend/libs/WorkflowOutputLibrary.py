"""Robot Framework keyword library for passing selected values between workflow stages."""

import json
import re
from pathlib import Path

from robot.libraries.BuiltIn import BuiltIn


class WorkflowOutputLibrary:
    ROBOT_LIBRARY_SCOPE = "SUITE"

    def set_workflow_output(self, name: str, value: str) -> None:
        """Emit a value that later AutoTest workflow steps can use as a Robot variable."""
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", name):
            raise ValueError("輸出名稱須使用大寫英文字母、數字與底線")
        if len(value) > 4096:
            raise ValueError("流程輸出值超過 4096 字元")
        path = Path(BuiltIn().get_variable_value("${OUTPUT DIR}")) / "workflow_outputs.json"
        outputs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        outputs[name] = value
        if len(outputs) > 16:
            raise ValueError("每個流程階段最多可輸出 16 個變數")
        path.write_text(json.dumps(outputs, ensure_ascii=False), encoding="utf-8")
