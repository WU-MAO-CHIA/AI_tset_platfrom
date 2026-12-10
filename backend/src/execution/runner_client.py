"""把一次 robot / pabot 執行交給獨立的 runner 容器（EXECUTION_RUNNER=remote）。

工作目錄（腳本、libs/）打包成 zip 送過去，runner 執行完把整個目錄（output.xml、報告、截圖）
打包回傳，解回原本的工作目錄。之後的解析、報告複製與本機執行完全相同。
runner 端見 runner/agent.py。
"""
import asyncio
import json
import logging
import os
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import BinaryIO

import httpx

from src.core.config import get_settings

MAX_RESULT_BYTES = 300 * 1024 * 1024
_MAX_ARCHIVE_OVERHEAD = 2 * 1024 * 1024
_CHUNK_BYTES = 1024 * 1024
_ENV_FILE = ".runner-env.json"
logger = logging.getLogger(__name__)


@dataclass
class ExecutionControl:
    unmanaged_processes: int = 0
    requested: bool = False
    cancellation_unconfirmed: bool = False


execution_control: ContextVar[ExecutionControl | None] = ContextVar("execution_control", default=None)


@contextmanager
def unmanaged_process():
    control = execution_control.get()
    if control is not None:
        control.unmanaged_processes += 1
    try:
        yield
    finally:
        if control is not None:
            control.unmanaged_processes -= 1
# Windows runner 一次只跑一個工作，忙碌時回 409：每隔 BUSY_RETRY_SEC 重送，最多等 BUSY_WAIT_SEC
BUSY_WAIT_SEC = 600
BUSY_RETRY_SEC = 5


class RunnerError(RuntimeError):
    """runner 無法連線或回應錯誤。"""


def _zip_dir(root: str, archive: BinaryIO, env: dict | None) -> None:
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, _dirs, files in os.walk(root):
            for fname in files:
                full = os.path.join(dirpath, fname)
                relative = os.path.relpath(full, root)
                if relative != _ENV_FILE and not os.path.islink(full):
                    zf.write(full, relative)
        if env is not None:
            zf.writestr(_ENV_FILE, json.dumps(env))


def _extract(archive: BinaryIO, dest: str) -> None:
    """解回工作目錄；runner 執行的是不受信任的腳本，路徑一律檢查不可跳出 dest。"""
    root = os.path.realpath(dest)
    total = 0
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename
            parts = PurePosixPath(name).parts
            if not name or name.startswith("/") or ".." in parts or "\\" in name or info.is_dir():
                continue
            total += info.file_size
            if total > MAX_RESULT_BYTES:
                raise RunnerError("runner output too large")
            target = os.path.realpath(os.path.join(root, *parts))
            if not target.startswith(root + os.sep):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                while chunk := src.read(1024 * 1024):
                    out.write(chunk)


async def _file_operation(fn, *args):
    # 取消時等檔案操作結束，避免背景執行緒使用已關閉的暫存檔。
    task = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.gather(task, return_exceptions=True)
        raise


async def _upload(archive: BinaryIO):
    while chunk := await _file_operation(archive.read, _CHUNK_BYTES):
        yield chunk


async def _receive_result(response: httpx.Response, workdir: str) -> dict:
    if response.status_code != 200:
        detail = await anext(response.aiter_bytes(chunk_size=2000), b"")
        try:
            detail = json.loads(detail).get("error", "")
        except (ValueError, AttributeError):
            detail = detail.decode("utf-8", errors="replace")[:200]
        raise RunnerError(f"測試執行器（runner）回應 HTTP {response.status_code}：{detail}")

    try:
        result = json.loads(response.headers.get("X-Runner-Result", "{}"))
        if not isinstance(result, dict):
            raise ValueError("invalid runner result")
        with tempfile.TemporaryFile() as archive:
            size = 0
            async for chunk in response.aiter_bytes(chunk_size=_CHUNK_BYTES):
                size += len(chunk)
                if size > MAX_RESULT_BYTES + _MAX_ARCHIVE_OVERHEAD:
                    raise RunnerError("runner output too large")
                await _file_operation(archive.write, chunk)
            await _file_operation(_extract, archive, workdir)
    except (ValueError, zipfile.BadZipFile) as exc:
        raise RunnerError("測試執行器（runner）回傳的結果格式錯誤") from exc
    return result


async def _cancel_remote_job(url: str, token: str, job_id: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.post(
                f"{url.rstrip('/')}/cancel/{job_id}", headers={"Authorization": f"Bearer {token}"},
            )
            response.raise_for_status()
    except httpx.HTTPError:
        control = execution_control.get()
        if control is not None:
            control.cancellation_unconfirmed = True
        logger.warning("Remote Runner did not confirm cancellation of job %s", job_id)


async def run_remote(workdir: str, spec: dict, env: dict, *, url: str | None = None,
                     token: str | None = None) -> dict:
    """回傳 {"returncode", "timed_out", "stderr_tail", ...}；失敗時 raise RunnerError。

    url / token 未指定時使用 docker compose 內建的 runner（RUNNER_URL / RUNNER_TOKEN）。
    """
    settings = get_settings()
    url = url or settings.runner_url
    token = settings.runner_token if token is None else token
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/zip",
    }
    # runner 端會在 spec.timeout 秒時結束整組行程，這裡多留時間給打包與傳輸
    timeout = httpx.Timeout(float(spec.get("timeout", 60)) + 120, connect=10)
    deadline = time.monotonic() + BUSY_WAIT_SEC
    job_id: str | None = None
    submitted = False
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            features = {}
            if spec.get("case_variables") or env:
                health = await client.get(
                    f"{url.rstrip('/')}/health", headers={"Authorization": headers["Authorization"]}, timeout=10,
                )
                if health.is_success:
                    try:
                        body = health.json()
                        if isinstance(body, dict):
                            features = body
                    except ValueError:
                        pass
            if spec.get("case_variables") and features.get("case_variables") is not True:
                raise RunnerError("測試執行器未接受案例變數檔，請確認執行器版本與連線憑證")
            archive_env = features.get("archive_env") is True
            env_spec = {"archive_env": True} if archive_env else {"env": env}
            job_spec = {**spec, **env_spec}
            if features.get("cancel_job") is True:
                job_id = uuid.uuid4().hex
                job_spec["job_id"] = job_id
            headers["X-Runner-Spec"] = json.dumps(job_spec)

            with tempfile.TemporaryFile() as archive:
                await _file_operation(_zip_dir, workdir, archive, env if archive_env else None)
                headers["Content-Length"] = str(archive.tell())
                while True:
                    archive.seek(0)
                    submitted = True
                    with nullcontext() if job_id else unmanaged_process():
                        async with client.stream(
                            "POST", f"{url.rstrip('/')}/run", content=_upload(archive), headers=headers,
                        ) as response:
                            if response.status_code != 409:
                                return await _receive_result(response, workdir)
                    submitted = False
                    if time.monotonic() + BUSY_RETRY_SEC > deadline:
                        raise RunnerError(f"測試執行器（runner）持續忙碌超過 {BUSY_WAIT_SEC // 60} 分鐘，請稍後再試")
                    await asyncio.sleep(BUSY_RETRY_SEC)
    except asyncio.CancelledError:
        if submitted and job_id:
            await _cancel_remote_job(url, token, job_id)
        raise
    except httpx.HTTPError as exc:
        if submitted and job_id:
            await _cancel_remote_job(url, token, job_id)
        elif submitted and (control := execution_control.get()) is not None:
            control.cancellation_unconfirmed = True
        raise RunnerError(f"無法連線到測試執行器（runner）：{exc.__class__.__name__}") from exc
