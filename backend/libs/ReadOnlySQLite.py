"""Portable RF keyword for the dedicated SQLite file selected by the runner."""
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from time import monotonic

from DatabaseLibrary import DatabaseLibrary
from robot.api.deco import keyword, library


@library
class ReadOnlySQLite:
    @keyword("Query Test Value")
    def query_test_value(self, sql: str, *parameters):
        """Read exactly one scalar, binding positional values to SQLite question marks."""
        path = Path(os.environ.get("AUTOTEST_RF_SQLITE_PATH", ""))
        if not path.is_absolute() or not path.is_file():
            raise ValueError("請先在執行環境設定可讀取的 AUTOTEST_RF_SQLITE_PATH 測試檔案")
        if len(sql) > 20000 or not re.match(r"^\s*SELECT\b", sql, re.IGNORECASE):
            raise ValueError("Query Test Value 僅支援單一 SELECT")
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
                deadline = monotonic() + 5
                conn.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
                db = DatabaseLibrary(log_query_results=False)
                # Register the open handle so the library never logs the file URI.
                db.connection_store.register_connection(conn, "sqlite3", "default")
                query = sql.strip().removesuffix(";")
                rows = db.query(f"SELECT * FROM (\n{query}\n) LIMIT 2", parameters=tuple(parameters))
        except sqlite3.Error:
            raise ValueError("唯讀查詢失敗，請確認 SQL、參數及測試資料庫設定") from None
        if len(rows) != 1 or len(rows[0]) != 1:
            raise ValueError("Query Test Value 預期查詢結果為一列一欄")
        return rows[0][0]
