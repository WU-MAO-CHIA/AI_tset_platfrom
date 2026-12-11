import re
from xml.etree import ElementTree as ET

from src.models.case_result import CaseResult
from src.models.execution_record import ExecutionRecord


_INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def render_junit(record: ExecutionRecord, results: list[CaseResult]) -> bytes:
    suite = ET.Element("testsuite", name=f"checklist:{record.checklist_id}")
    for result in results:
        case = result.test_case
        label = f"{case.case_number} {case.name}" if case else result.test_case_id
        entry = ET.SubElement(suite, "testcase", {
            "classname": "AutoTest", "name": _INVALID_XML.sub("", label),
            "time": f"{(result.elapsed_ms or 0) / 1000:.3f}",
        })
        if result.status == "failed":
            ET.SubElement(entry, "failure", message="測試案例未通過")
        elif result.status == "skipped":
            ET.SubElement(entry, "skipped")
        elif result.status != "passed":
            ET.SubElement(entry, "error", message=f"執行狀態 {result.status}")

    reconciliation = record.reconciliation
    if reconciliation and reconciliation["status"] != "skipped":
        entry = ET.SubElement(suite, "testcase", classname="AutoTest", name="交易對帳", time="0")
        if reconciliation["status"] == "failed":
            ET.SubElement(entry, "failure", message="交易欄位不一致")
        elif reconciliation["status"] != "passed":
            ET.SubElement(entry, "error", message="交易對帳執行錯誤")
    if record.status != "completed" and not (suite.findall(".//failure") or suite.findall(".//error")):
        entry = ET.SubElement(suite, "testcase", classname="AutoTest", name="清單執行", time="0")
        ET.SubElement(entry, "error", message=f"執行狀態 {record.status}")
    suite.attrib.update({
        "tests": str(len(suite)),
        "failures": str(len(suite.findall(".//failure"))),
        "errors": str(len(suite.findall(".//error"))),
        "skipped": str(len(suite.findall(".//skipped"))),
        "time": f"{sum((result.elapsed_ms or 0) for result in results) / 1000:.3f}",
    })
    return ET.tostring(suite, encoding="utf-8", xml_declaration=True)
