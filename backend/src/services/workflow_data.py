import json
from pathlib import Path

from robot.utils import normalize


WORKFLOW_OUTPUT_FILE = "workflow_outputs.json"


def merge_workflow_inputs(variables: dict[str, str] | None, inputs: dict[str, str]) -> dict[str, str]:
    merged = {normalize(key, ignore="_"): (key, value) for key, value in (variables or {}).items()}
    merged.update({normalize(key, ignore="_"): (key, value) for key, value in inputs.items()})
    return dict(merged.values())


def read_workflow_outputs(path: Path, output_names: list[str]) -> dict[str, str]:
    max_size = 512 * 1024
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("找不到流程輸出檔")
        with path.open("rb") as file:
            data = file.read(max_size + 1)
        if len(data) > max_size:
            raise ValueError("流程輸出檔超過大小上限")
        outputs = json.loads(data)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("流程輸出檔無法讀取") from exc
    if not isinstance(outputs, dict) or any(
        not isinstance(outputs.get(name), str) or len(outputs[name]) > 4096 for name in output_names
    ):
        raise ValueError("流程輸出缺少已設定的變數，或值超出長度上限")
    return {name: outputs[name] for name in output_names}
