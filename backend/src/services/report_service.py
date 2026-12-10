import base64
import html
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Optional

from jinja2 import Environment, FileSystemLoader
from pathlib import Path
from urllib.parse import quote, unquote

from src.core.path_utils import safe_join


_IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp",
}
_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov"}
_MAX_EMBEDDED_IMAGE_BYTES = 5 * 1024 * 1024
_MAX_EMBEDDED_TOTAL_BYTES = 20 * 1024 * 1024


def _parse_rf_timestamp(ts: str) -> Optional[datetime]:
    """Parse Robot Framework timestamp: 20260519 10:00:00.100"""
    try:
        return datetime.strptime(ts.strip(), "%Y%m%d %H:%M:%S.%f")
    except (ValueError, AttributeError):
        return None


def _ts_diff_ms(start: str, end: str) -> int:
    s = _parse_rf_timestamp(start)
    e = _parse_rf_timestamp(end)
    if s and e:
        return max(0, int((e - s).total_seconds() * 1000))
    return 0


class ReportService:
    MAX_XML_BYTES = 5 * 1024 * 1024

    def collect_media(self, directory: Path, reports_root: Path) -> list[dict]:
        """Index files in a suite's output folder without copying the artifacts."""
        reports_root = reports_root.resolve()
        directory = directory.resolve()
        if directory == reports_root or not directory.is_relative_to(reports_root):
            return []
        execution_id = directory.relative_to(reports_root).parts[0]
        execution_dir = reports_root / execution_id
        media = []
        for parent, dirs, files in os.walk(directory):
            dirs[:] = sorted(name for name in dirs if name not in {"libs", "robot_scripts", "pabot_results"})
            for name in sorted(files):
                path = Path(parent) / name
                extension = path.suffix.lower()
                if extension not in _IMAGE_TYPES and extension not in _VIDEO_EXTENSIONS:
                    continue
                if path.is_symlink() or not path.is_file():
                    continue
                relative = quote(path.relative_to(execution_dir).as_posix())
                media.append({
                    "media_type": "screenshot" if extension in _IMAGE_TYPES else "video",
                    "file_path": f"executions/{quote(execution_id)}/rf-report/{relative}",
                })
        return media

    def collect_pabot_media(self, execution_dir: Path) -> dict[str, list[dict]]:
        """Pabot writes one output.xml per suite under pabot_results."""
        by_case: dict[str, list[dict]] = {}
        for output in sorted((execution_dir / "pabot_results").glob("*/output.xml")):
            try:
                if output.is_symlink() or output.stat().st_size > self.MAX_XML_BYTES:
                    continue
                results = self.parse_per_test_results(output.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                continue
            case_numbers = {result["case_number"] for result in results}
            if len(case_numbers) == 1:
                case_number = case_numbers.pop()
                by_case.setdefault(case_number, []).extend(self.collect_media(output.parent, execution_dir.parent))
        return by_case

    def embed_screenshots(
        self, case_results: list[dict], execution_id: str, reports_root: str, media_root: str,
    ) -> None:
        """Embed trusted raster types from this execution for offline HTML export."""
        prefix = f"executions/{quote(execution_id)}/rf-report/"
        legacy_prefix = f"media/results/{execution_id}/screenshots/"
        remaining = _MAX_EMBEDDED_TOTAL_BYTES
        for result in case_results:
            for media in result["media"]:
                if media["media_type"] != "screenshot" or not media.get("file_path"):
                    continue
                stored = media["file_path"]
                try:
                    if stored.startswith(prefix):
                        path = safe_join(safe_join(reports_root, execution_id), unquote(stored[len(prefix):]))
                    elif stored.startswith(legacy_prefix):
                        base = safe_join(media_root, "results", execution_id, "screenshots")
                        path = safe_join(base, unquote(stored[len(legacy_prefix):]))
                    else:
                        continue
                    content_type = _IMAGE_TYPES.get(path.suffix.lower())
                    limit = min(remaining, _MAX_EMBEDDED_IMAGE_BYTES)
                    if not content_type or not path.is_file() or path.stat().st_size > limit:
                        continue
                    with path.open("rb") as image:
                        data = image.read(limit + 1)
                    if not data or len(data) > limit:
                        continue
                except (OSError, ValueError):
                    continue
                media["inline_src"] = f"data:{content_type};base64,{base64.b64encode(data).decode('ascii')}"
                remaining -= len(data)

    def _check_xml_size(self, xml_content: str) -> bool:
        return len(xml_content.encode("utf-8")) <= self.MAX_XML_BYTES

    def parse_per_test_results(self, xml_content: str) -> list[dict]:
        """Extract per-test results from output.xml, keyed by suite source file basename."""
        if not self._check_xml_size(xml_content):
            return []
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError:
            return []

        results = []
        for suite in root.iter("suite"):
            source = suite.get("source", "")
            suite_basename = Path(source).stem if source else suite.get("name", "")
            for test in suite.findall("test"):
                status_el = test.find("status")
                if status_el is None:
                    continue
                rf_status = status_el.get("status", "FAIL")
                rf7_elapsed = status_el.get("elapsed")
                if rf7_elapsed is not None:
                    try:
                        elapsed = max(0, int(float(rf7_elapsed) * 1000))
                    except (ValueError, TypeError):
                        elapsed = 0
                else:
                    start_ts = status_el.get("starttime", "")
                    end_ts = status_el.get("endtime", "")
                    elapsed = _ts_diff_ms(start_ts, end_ts)
                failure_message = None
                if rf_status == "FAIL":
                    for msg_el in test.iter("msg"):
                        if msg_el.get("level") == "FAIL":
                            failure_message = msg_el.text
                            break
                results.append({
                    "case_number": suite_basename,
                    "test_name": test.get("name", ""),
                    "status": "passed" if rf_status == "PASS" else "failed",
                    "elapsed_ms": elapsed,
                    "failure_message": failure_message,
                })
        return results

    def parse_xml(self, xml_content: str) -> dict:
        if not self._check_xml_size(xml_content):
            return {"status": "error", "passed_count": 0, "failed_count": 0, "elapsed_ms": 0, "failure_message": "XML too large"}
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError:
            return {"status": "error", "passed_count": 0, "failed_count": 0, "elapsed_ms": 0, "failure_message": "Invalid XML"}

        stats_el = root.find(".//statistics/total/stat")
        if stats_el is not None:
            passed = int(stats_el.get("pass", "0"))
            failed = int(stats_el.get("fail", "0"))
        else:
            passed = failed = 0

        status = "passed" if failed == 0 and passed > 0 else ("failed" if failed > 0 else "error")

        suite_status = root.find(".//suite/status")
        elapsed = 0
        if suite_status is not None:
            # RF 7+ uses start/elapsed (seconds float); older RF uses starttime/endtime
            rf7_elapsed = suite_status.get("elapsed")
            if rf7_elapsed is not None:
                try:
                    elapsed = max(0, int(float(rf7_elapsed) * 1000))
                except (ValueError, TypeError):
                    elapsed = 0
            else:
                start = suite_status.get("starttime", "")
                end = suite_status.get("endtime", "")
                elapsed = _ts_diff_ms(start, end)

        # Extract failure message from first failed test
        failure_message = None
        for test in root.findall(".//test"):
            test_status = test.find("status")
            if test_status is not None and test_status.get("status") == "FAIL":
                for msg in test.findall(".//msg[@level='FAIL']"):
                    failure_message = msg.text
                    break
                if failure_message:
                    break

        return {
            "status": status,
            "passed_count": passed,
            "failed_count": failed,
            "elapsed_ms": elapsed,
            "failure_message": failure_message,
        }

    def _map_status(self, rf_status: str) -> str:
        mapping = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}
        return mapping.get(rf_status.upper(), "error")

    def extract_media_paths(self, xml_content: str) -> list[str]:
        paths = []
        if not self._check_xml_size(xml_content):
            return paths
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError:
            return paths

        screenshot_kws = {"take screenshot", "capture page screenshot", "screenshot"}
        for kw in root.findall(".//kw"):
            kw_name = (kw.get("name") or "").lower()
            if any(s in kw_name for s in screenshot_kws):
                for msg in kw.findall("msg"):
                    text = msg.text or ""
                    if re.search(r"\.(png|jpg|jpeg|webp)$", text.strip(), re.IGNORECASE):
                        paths.append(text.strip())
        return paths

    def export_report(self, execution_data: dict, case_results: list[dict]) -> str:
        templates_dir = Path(__file__).parent.parent / "templates"
        if templates_dir.exists():
            env = Environment(loader=FileSystemLoader(str(templates_dir)), autoescape=True)
            try:
                template = env.get_template("report.html.j2")
                return template.render(execution=execution_data, results=case_results)
            except Exception:
                pass

        # Inline fallback template（主模板遺失時）：所有外部字串一律 escape，避免 Stored XSS。
        passed = sum(1 for r in case_results if r.get("status") == "passed")
        failed = len(case_results) - passed
        rows = ""
        for r in case_results:
            status_class = "pass" if r.get("status") == "passed" else "fail"
            rows += (
                f"<tr class='{status_class}'>"
                f"<td>{html.escape(str(r.get('case_name', '')))}</td>"
                f"<td>{html.escape(str(r.get('status', '')))}</td>"
                f"<td>{html.escape(str(r.get('elapsed_ms', 0)))}ms</td>"
                f"<td>{html.escape(str(r.get('failure_message', '') or ''))}</td>"
                f"</tr>"
            )
        return f"""<!DOCTYPE html>
<html lang="zh-TW">
<head><meta charset="UTF-8"><title>執行報告 {html.escape(str(execution_data.get('id', '')))}</title></head>
<body>
<h1>執行報告</h1>
<p>執行 ID：{html.escape(str(execution_data.get('id', '')))}</p>
<p>狀態：{html.escape(str(execution_data.get('status', '')))} | 通過：{passed} | 失敗：{failed}</p>
<table border="1">
<thead><tr><th>案例名稱</th><th>狀態</th><th>耗時</th><th>失敗訊息</th></tr></thead>
<tbody>{rows}</tbody>
</table>
</body>
</html>"""
