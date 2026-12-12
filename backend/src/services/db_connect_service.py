import asyncio
import re
import sqlite3
from pathlib import Path
from time import monotonic
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import SQLAlchemyError

from src.core.secret_box import SecretDecryptError, decrypt_secret, encrypt_secret
from src.services.external_database import external_rows, validate_external_url

MAX_ROWS = 1000
_ENCRYPTED_PREFIX = "encrypted:v1:"

_SELECT_RE = re.compile(r"^select\b", re.IGNORECASE)
_WITH_RE = re.compile(r"^with\b", re.IGNORECASE)
_SELECT_WORD_RE = re.compile(r"\bselect\b", re.IGNORECASE)
_EXPLAIN_SELECT_RE = re.compile(r"^explain\s+(query\s+plan\s+)?select\b", re.IGNORECASE)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_STRING_LITERAL_RE = re.compile(r"('([^']|'')*')|(\"([^\"]|\"\")*\")|(`[^`]*`)", re.DOTALL)
_DANGEROUS_FUNC_RE = re.compile(r"\b(load_extension|readfile|writefile)\s*\(", re.IGNORECASE)
# WITH...SELECT 內的 DML/DDL 關鍵字（先去字串/註解再比對，避免誤判 'delete' 字串值）
_DML_DDL_RE = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|pragma|vacuum|reindex|replace|truncate)\b",
    re.IGNORECASE,
)
_UNSAFE_EXTERNAL_RE = re.compile(
    r"\b(into|call|exec|execute|copy|openrowset|openquery|opendatasource|set_config|load_file)\b",
    re.IGNORECASE,
)


def named_query_parameters(sql: str) -> set[str]:
    query = _STRING_LITERAL_RE.sub(" ", sql)
    query = _BLOCK_COMMENT_RE.sub(" ", query)
    query = _LINE_COMMENT_RE.sub(" ", query)
    return set(re.findall(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)", query))


def seal_db_connection(connection_string: str) -> str:
    return _ENCRYPTED_PREFIX + encrypt_secret(connection_string)


def _stored_connection(connection_string: str) -> str:
    if not connection_string.startswith(_ENCRYPTED_PREFIX):
        return connection_string
    try:
        return decrypt_secret(connection_string.removeprefix(_ENCRYPTED_PREFIX))
    except SecretDecryptError as exc:
        raise ValueError("query_error: database connection could not be decrypted") from exc


def validate_db_connection(connection_string: str) -> URL:
    try:
        url = make_url(connection_string)
    except Exception as exc:
        raise ValueError("query_error: invalid connection string") from exc
    if url.get_backend_name() == "sqlite":
        _validate_sqlite_only(connection_string)
        return url
    return validate_external_url(url)


def _validate_external_query(sql: str) -> None:
    query = _STRING_LITERAL_RE.sub(" ", sql)
    query = _LINE_COMMENT_RE.sub(" ", _BLOCK_COMMENT_RE.sub(" ", query))
    if _DML_DDL_RE.search(query) or _UNSAFE_EXTERNAL_RE.search(query):
        raise ValueError("query_error: external test data only allows read-only SELECT queries")


def _validate_sqlite_only(connection_string: str) -> None:
    """MVP 僅允許 SQLite（與文件一致），阻擋 postgres/mysql 等 SSRF/內網橫移。"""
    try:
        url = make_url(connection_string)
    except Exception as exc:
        raise ValueError("query_error: invalid connection string") from exc
    driver = (url.drivername or "").split("+")[0].lower()
    if driver != "sqlite":
        raise ValueError("query_error: only sqlite connections are allowed in MVP")
    _validate_sqlite_target(url)


def _platform_data_paths() -> tuple[list[Path], list[Path]]:
    """平台自己的資料（自身 DB 檔、附件、執行報告），外部連線不得指向。回傳 (檔案, 目錄)。"""
    from src.core.config import get_settings

    settings = get_settings()
    files: list[Path] = []
    app_db = make_url(settings.database_url).database
    if app_db and app_db != ":memory:":
        files.append(Path(app_db).resolve())
    dirs = [Path(settings.media_root).resolve(), Path(settings.execution_reports_dir).resolve()]
    return files, dirs


def _validate_sqlite_target(url) -> None:
    """擋住以 SQLite 連線讀取平台自己的資料庫（帳號密碼雜湊、測試帳密）。"""
    database = url.database or ""
    if not database or database == ":memory:":
        return
    # file: URI 或 ?uri=true 可改寫實際開啟的路徑，一律不接受
    if database.lower().startswith("file:") or "uri" in {k.lower() for k in url.query}:
        raise ValueError("query_error: sqlite URI filenames are not allowed")
    target = Path(database).resolve()
    files, dirs = _platform_data_paths()
    # 含 WAL 模式的 -wal / -shm 附屬檔
    blocked_files = {f.with_name(f.name + suffix) for f in files for suffix in ("", "-wal", "-shm", "-journal")}
    if target in blocked_files or any(target.is_relative_to(d) for d in dirs):
        raise ValueError("query_error: connections to the platform's own data are not allowed")


def _sanitize_error() -> str:
    # 不回傳底層 driver 訊息，避免洩露 host/port/路徑造成掃描 oracle。
    return "connection failed or query error"


def _strip_leading_comments(sql: str) -> str:
    """移除開頭的空白、-- 行註解、/* */ 區塊註解，回到第一個有效 token。"""
    s = sql.strip()
    while True:
        if s.startswith("--"):
            nl = s.find("\n")
            s = s[nl + 1:].strip() if nl != -1 else ""
            continue
        if s.startswith("/*"):
            m = _BLOCK_COMMENT_RE.match(s)
            if not m:
                raise ValueError("query_error: unterminated block comment")
            s = s[m.end():].strip()
            continue
        return s


def _validate_select_only(sql: str) -> None:
    """唯讀限制：只允許單一 SELECT / WITH...SELECT / EXPLAIN SELECT，擋 DML/DDL 與堆疊查詢。"""
    if "\x00" in sql:
        raise ValueError("query_error: invalid character in sql")
    s = _strip_leading_comments(sql)
    if not s:
        raise ValueError("query_error: sql is empty")
    # 僅允許結尾一個分號；中間出現分號代表堆疊查詢一律拒絕。
    # （先去字串字面量再檢查，避免 WHERE name='a;b' 這類合法查詢被誤殺）
    body = s.rstrip()
    if body.endswith(";"):
        body = body[:-1].rstrip()
    _scrubbed_for_semicolon = _STRING_LITERAL_RE.sub(" ", body)
    if ";" in _scrubbed_for_semicolon:
        raise ValueError("query_error: only a single SELECT statement is allowed")
    head = _strip_leading_comments(body)
    if _SELECT_RE.match(head) or _EXPLAIN_SELECT_RE.match(head):
        pass
    elif _WITH_RE.match(head):
        # CTE：去字串/註解後不得含 DML/DDL，且必須是 WITH...SELECT（擋 WITH...DELETE/INSERT）。
        scrubbed = _STRING_LITERAL_RE.sub(" ", body)
        scrubbed = _BLOCK_COMMENT_RE.sub(" ", scrubbed)
        scrubbed = _LINE_COMMENT_RE.sub(" ", scrubbed)
        if _DML_DDL_RE.search(scrubbed):
            raise ValueError("query_error: only SELECT statements are allowed")
        if not _SELECT_WORD_RE.search(scrubbed):
            raise ValueError("query_error: only SELECT statements are allowed")
    else:
        raise ValueError("query_error: only SELECT statements are allowed")
    if _DANGEROUS_FUNC_RE.search(body):
        raise ValueError("query_error: disallowed function in SELECT")


class DBConnectionService:
    """Manages connections to external databases.
    Uses its own isolated engine, separate from the app's async engine.
    """

    async def test_connection(self, connection_string: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._test_connection, connection_string)

    def _test_connection(self, connection_string: str) -> dict[str, Any]:
        if not connection_string:
            return {"success": False, "error": "connection_string is empty"}
        try:
            connection_string = _stored_connection(connection_string)
            url = validate_db_connection(connection_string)
            if url.get_backend_name() != "sqlite":
                external_rows(url, "SELECT 1", None, 1, 5)
                return {"success": True, "error": None}
            engine = create_engine(url, connect_args={"timeout": 5})
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
            finally:
                engine.dispose()
            return {"success": True, "error": None}
        except ValueError as exc:
            # 保留驗證類錯誤的可讀訊息（不含底層細節）
            return {"success": False, "error": str(exc)}
        except Exception:
            return {"success": False, "error": _sanitize_error()}

    async def execute_query(self, connection_string: str, sql: str, timeout: int = 10) -> dict[str, Any]:
        return await asyncio.to_thread(self._execute_query, connection_string, sql, timeout)

    async def fetch_test_rows(
        self, connection_string: str, sql: str, row_limit: int, parameters: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._fetch_test_rows, connection_string, sql, row_limit, parameters)

    def _fetch_test_rows(
        self, connection_string: str, sql: str, row_limit: int, parameters: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        connection_string = _stored_connection(connection_string)
        url = validate_db_connection(connection_string)
        _validate_select_only(sql)
        if url.get_backend_name() != "sqlite":
            _validate_external_query(sql)
            columns, rows = external_rows(url, sql, parameters, row_limit + 1, 5)
            _validate_test_rows(columns, rows, row_limit)
            return {"columns": columns, "rows": rows}
        database = url.database
        if not database or database == ":memory:":
            raise ValueError("動態測資需要已存在的 SQLite 檔案")
        path = Path(database).resolve()
        deadline = monotonic() + 5
        try:
            connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
            try:
                connection.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
                if hasattr(connection, "setlimit"):
                    connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
                cursor = connection.execute(sql, parameters or {})
                columns = [item[0] for item in cursor.description or ()]
                rows = cursor.fetchmany(row_limit + 1)
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise ValueError("動態測資查詢失敗或逾時") from exc
        _validate_test_rows(columns, rows, row_limit)
        return {"columns": columns, "rows": [dict(zip(columns, row)) for row in rows]}

    def _execute_query(self, connection_string: str, sql: str, timeout: int) -> dict[str, Any]:
        if not connection_string:
            raise ValueError("query_error: connection_string is empty")
        if not sql or not sql.strip():
            raise ValueError("query_error: sql is empty")
        if len(sql) > 20000:
            raise ValueError("query_error: sql too long")
        _validate_select_only(sql)
        url = validate_db_connection(_stored_connection(connection_string))
        if url.get_backend_name() != "sqlite":
            _validate_external_query(sql)
            columns, rows = external_rows(url, sql, None, MAX_ROWS, timeout)
            return {"columns": columns, "rows": rows}
        try:
            engine = create_engine(url, connect_args={"timeout": timeout})
            try:
                with engine.connect() as conn:
                    conn.exec_driver_sql("PRAGMA query_only = ON")
                    result = conn.execute(text(sql))
                    columns = list(result.keys()) if result.returns_rows else []
                    rows = [dict(zip(columns, row)) for row in result.fetchmany(MAX_ROWS)] if columns else []
            finally:
                engine.dispose()
            return {"columns": columns, "rows": rows}
        except SQLAlchemyError as exc:
            raise ValueError(f"query_error: {_sanitize_error()}") from exc
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"query_error: {_sanitize_error()}") from exc


def _validate_test_rows(columns: list[str], rows: list, row_limit: int) -> None:
    if not columns or len(set(columns)) != len(columns):
        raise ValueError("查詢必須回傳名稱唯一的欄位")
    if not rows:
        raise ValueError("動態測資查詢沒有回傳任何資料")
    if len(rows) > row_limit:
        raise ValueError(f"動態測資超過 {row_limit} 筆，請縮小查詢範圍")
