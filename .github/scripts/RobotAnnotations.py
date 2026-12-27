"""Publish one GitHub Checks annotation per Notepad++ Robot Framework test."""

import json

from robot.api import logger


class RobotAnnotations:
    ROBOT_LISTENER_API_VERSION = 3

    def __init__(self):
        self.failures = []

    def start_test(self, data, result):
        self.failures.clear()

    def end_keyword(self, data, result):
        # Robot's XML omits keyword line numbers. Capture them during execution.
        if result.failed:
            self.failures.append((result, data.lineno))

    def end_test(self, data, result):
        line = data.lineno
        summary = {
            "test": result.name,
            "status": result.status,
            "elapsed_ms": round(result.elapsed_time.total_seconds() * 1000),
        }
        if not result.passed:
            summary["message"] = result.message[:2000]
            # Inner keywords finish first. Ignore failures caught by TRY or a successful retry.
            for keyword, lineno in self.failures:
                parent = keyword.parent
                while parent is not None and parent is not result and parent.failed:
                    parent = parent.parent
                if parent is result:
                    summary["keyword"] = keyword.name
                    line = lineno or line
                    break
        summary["line"] = line
        level = "notice" if result.passed else "error"
        # Keep the workflow command on one line, including untrusted exception text.
        message = json.dumps(summary, ensure_ascii=False).replace("%", "%25")
        logger.console(
            f"::{level} title=Robot Framework,file=runner/examples/notepadpp.robot,line={line}::{message}"
        )
