import ssl
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from src.core.config import get_settings


_DRIVERS = {
    "postgresql": ("postgresql+psycopg", 5432),
    "mysql": ("mysql+pymysql", 3306),
    "mssql": ("mssql+pyodbc", 1433),
}


def validate_external_url(url: URL) -> URL:
    driver = _DRIVERS.get(url.get_backend_name())
    if driver is None or url.drivername not in {url.get_backend_name(), driver[0]}:
        raise ValueError("query_error: unsupported database driver")
    if not (url.host and url.database and url.username and url.password) or url.query:
        raise ValueError("query_error: external databases need a host, database, user and password without URL options")
    if any(character in url.host for character in (",", ";", "\\", "/", "\x00")):
        raise ValueError("query_error: invalid database host")
    port = url.port if url.port is not None else driver[1]
    host = f"[{url.host.lower()}]" if ":" in url.host else url.host.lower()
    target = f"{url.get_backend_name()}://{host}:{port}"
    allowed = {item.strip().lower() for item in get_settings().test_db_allowed_targets.split(",") if item.strip()}
    if target not in allowed:
        raise ValueError("query_error: database target is not enabled for test data")
    return url.set(drivername=driver[0], port=port)


def _connection_options(url: URL, timeout: int) -> tuple[URL, dict]:
    backend = url.get_backend_name()
    ca_file = get_settings().test_db_ca_file.strip()
    if backend == "postgresql":
        args = {
            "connect_timeout": timeout, "sslmode": "verify-full", "gssencmode": "disable",
            "options": f"-c default_transaction_read_only=on -c statement_timeout={timeout * 1000}",
        }
        if ca_file:
            args["sslrootcert"] = ca_file
        return url, args
    if backend == "mysql":
        return url, {"connect_timeout": timeout, "read_timeout": timeout, "write_timeout": timeout,
                     "ssl": ssl.create_default_context(cafile=ca_file or None), "local_infile": False}
    url = url.set(query={"driver": "ODBC Driver 18 for SQL Server", "Encrypt": "yes",
                         "TrustServerCertificate": "no", "ApplicationIntent": "ReadOnly"})
    return url, {"timeout": timeout}


def external_rows(
    url: URL, sql: str, parameters: dict[str, str] | None, max_rows: int, timeout: int,
) -> tuple[list[str], list[dict[str, Any]]]:
    try:
        connect_url, args = _connection_options(url, timeout)
        engine = create_engine(connect_url, connect_args=args, hide_parameters=True, poolclass=NullPool)
    except ImportError as exc:
        raise ValueError("query_error: install the optional database connector") from exc
    except Exception as exc:
        raise ValueError("query_error: external database initialization failed") from exc

    try:
        with engine.connect() as conn:
            backend = url.get_backend_name()
            if backend == "mysql":
                conn.exec_driver_sql(f"SET SESSION MAX_EXECUTION_TIME = {timeout * 1000}")
                conn.exec_driver_sql("START TRANSACTION READ ONLY")
            elif backend == "mssql":
                conn.connection.driver_connection.timeout = timeout
            if backend in {"postgresql", "mysql"}:
                conn = conn.execution_options(stream_results=True, max_row_buffer=max_rows)
            with conn.execute(text(sql), parameters or {}) as result:
                columns = list(result.keys()) if result.returns_rows else []
                rows = [dict(zip(columns, row)) for row in result.fetchmany(max_rows)] if columns else []
        return columns, rows
    except Exception as exc:
        raise ValueError("query_error: external database query failed or timed out") from exc
    finally:
        engine.dispose()
