"""Trigger an AutoTest checklist, wait for its results and write a JUnit artifact."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checklist_id")
    parser.add_argument("--request-id", required=True, help="stable identifier for this CI job")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--junit", type=Path, default=Path("junit.xml"))
    args = parser.parse_args()

    url = os.environ.get("AUTOTEST_URL", "").rstrip("/")
    token = os.environ.get("AUTOTEST_CI_TOKEN", "")
    parsed = urlsplit(url)
    if not token or parsed.scheme not in {"https", "http"} or not parsed.hostname:
        parser.error("set AUTOTEST_URL and AUTOTEST_CI_TOKEN")
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    deadline = time.monotonic() + args.timeout
    opener = build_opener(NoRedirect())

    def request(path: str, trigger: bool = False) -> bytes:
        headers = {"Authorization": f"Bearer {token}"}
        body = None
        if trigger:
            headers.update({"Content-Type": "application/json", "Idempotency-Key": args.request_id})
            body = b"{}"
        timeout = min(15, deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError("等待清單執行逾時")
        with opener.open(Request(url + path, data=body, headers=headers), timeout=timeout) as response:
            return response.read()

    checklist_id = quote(args.checklist_id, safe="")
    run = json.loads(request(f"/api/v1/ci/checklists/{checklist_id}/executions", trigger=True))
    execution_id = quote(run["execution_id"], safe="")
    print(f"AutoTest execution: {execution_id}", flush=True)
    execution_path = f"/api/v1/ci/executions/{execution_id}"
    while not run["terminal"]:
        time.sleep(min(3, max(0, deadline - time.monotonic())))
        run = json.loads(request(execution_path))
    args.junit.write_bytes(request(f"{execution_path}/junit.xml"))
    print(json.dumps(run, ensure_ascii=False))
    return 0 if run["status"] == "completed" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print(f"AutoTest CI failed: {exc}", file=sys.stderr)
        sys.exit(2)
