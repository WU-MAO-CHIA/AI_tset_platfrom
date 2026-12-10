import asyncio
import csv
import io
import time
import uuid
from typing import Optional
from itertools import islice

IMPORT_TOKEN_TTL_SEC = 30 * 60
MAX_PENDING_IMPORTS = 200
_pending_imports: dict[str, dict] = {}


def _prune_pending_imports() -> None:
    now = time.monotonic()
    expired = [tok for tok, entry in _pending_imports.items() if now - entry["created_at"] > IMPORT_TOKEN_TTL_SEC]
    for tok in expired:
        _pending_imports.pop(tok, None)
    while len(_pending_imports) > MAX_PENDING_IMPORTS:
        oldest = min(_pending_imports, key=lambda k: _pending_imports[k]["created_at"])
        _pending_imports.pop(oldest, None)


def store_pending_import(case_id: str, import_token: str, columns: list[str], rows: list[dict]) -> None:
    _prune_pending_imports()
    _pending_imports[import_token] = {
        "case_id": case_id,
        "columns": list(columns),
        "rows": list(rows),
        "created_at": time.monotonic(),
    }


def consume_pending_import(case_id: str, import_token: str) -> Optional[dict]:
    _prune_pending_imports()
    entry = _pending_imports.get(import_token)
    if not entry or entry["case_id"] != case_id:
        return None
    return _pending_imports.pop(import_token, None)


def _find_col(columns: list[str], candidates: tuple[str, ...]) -> Optional[str]:
    lowered = {c.strip().lower(): c for c in columns if c and c.strip()}
    for cand in candidates:
        if cand in lowered:
            return lowered[cand]
    return None


def rows_to_test_data(columns: list[str], rows: list[dict], import_token: str, start_index: int = 0) -> list[dict]:
    """將解析出的表格列轉成 TestData 欄位字典清單。

    支援兩種格式：
    1. 結構化 4 欄格式（含 field_name / 欄位名稱 / 易讀名稱）
    2. 鍵值寬表格式（每個欄名為一個變數，如 username, password）
    """
    items: list[dict] = []
    field_col = _find_col(columns, ("field_name", "欄位名稱", "易讀名稱"))
    if field_col:
        rf_col = _find_col(columns, ("rf_variable", "rf 變數", "rf變數"))
        val_col = _find_col(columns, ("field_value", "預設值", "value", "值"))
        desc_col = _find_col(columns, ("description", "說明"))
        idx = start_index
        for row in rows:
            fname = str(row.get(field_col, "") or "").strip()
            if not fname:
                continue
            raw_rf = str(row.get(rf_col, "") or "").strip() if rf_col else ""
            val = str(row.get(val_col, "") or "") if val_col else ""
            desc = str(row.get(desc_col, "") or "").strip() if desc_col else ""
            items.append({
                "field_name": fname,
                "rf_variable": raw_rf or f"${{{fname}}}",
                "field_value": val,
                "description": desc or None,
                "source": "import",
                "import_source_id": import_token,
                "row_index": idx,
            })
            idx += 1
        return items

    idx = start_index
    clean_cols = [c for c in columns if c and c.strip()]
    for row in rows:
        for col in clean_cols:
            col_name = col.strip()
            val = row.get(col, "")
            val_str = "" if val is None else str(val)
            if len(rows) > 1 and val_str == "":
                continue
            items.append({
                "field_name": col_name,
                "rf_variable": f"${{{col_name}}}",
                "field_value": val_str,
                "description": None,
                "source": "import",
                "import_source_id": import_token,
                "row_index": idx,
            })
            idx += 1
    return items


class FileParserService:
    # Default 10MB limit, can be overridden per call
    MAX_FILE_SIZE = 10 * 1024 * 1024
    MAX_ROWS = 5000
    MAX_COLS = 50

    def _generate_import_token(self) -> str:
        return str(uuid.uuid4())

    def _sanitize_rows(self, data_rows: list[dict]) -> tuple[list[dict], list[str]]:
        """截斷超大匯入並對 Excel 公式前綴發出警告（防 CSV formula injection）。"""
        warnings: list[str] = []
        if len(data_rows) > self.MAX_ROWS:
            warnings.append(f"rows_truncated: only first {self.MAX_ROWS} rows kept")
            data_rows = data_rows[: self.MAX_ROWS]
        for row in data_rows:
            if len(row) > self.MAX_COLS:
                warnings.append("cols_truncated: too many columns")
                break
        has_formula = any(
            isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "|")
            for row in data_rows[:100]
            for v in row.values()
        )
        if has_formula:
            warnings.append("formula_cells: cells starting with =,+,-,@,| are kept as text; review before opening in Excel")
        return data_rows, warnings

    def _check_file_size(self, data: bytes) -> None:
        if len(data) > self.MAX_FILE_SIZE:
            raise ValueError(f"file_too_large: File size {len(data)} bytes exceeds limit {self.MAX_FILE_SIZE} bytes")

    async def parse_excel(self, data: bytes) -> dict:
        return await asyncio.to_thread(self._parse_excel, data)

    def _parse_excel(self, data: bytes) -> dict:
        self._check_file_size(data)
        try:
            import openpyxl
        except ImportError as e:
            raise ImportError("openpyxl is required for Excel parsing") from e

        if not data:
            raise ValueError("empty_file")

        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
        except Exception as e:
            raise ValueError("invalid_format") from e

        try:
            sheet = wb.active
            width = min(sheet.max_column or self.MAX_COLS, self.MAX_COLS)
            rows = list(islice(
                sheet.iter_rows(max_col=width, values_only=True), self.MAX_ROWS + 1,
            ))
        finally:
            wb.close()
        if not rows:
            raise ValueError("empty_file")

        headers = [str(h) if h is not None else "" for h in rows[0]]
        data_rows = [
            {header: (str(value) if value is not None else "") for header, value in zip(headers, row)}
            for row in rows[1:]
            if any(v is not None for v in row)
        ]
        data_rows, warnings = self._sanitize_rows(data_rows)

        preview = data_rows[:10]
        return {
            "columns": headers,
            "preview": preview,
            "total_rows": len(data_rows),
            "warnings": warnings,
            "import_token": self._generate_import_token(),
            "_rows": data_rows,
        }

    async def parse_csv(self, data: bytes, delimiter: str = ",") -> dict:
        self._check_file_size(data)
        if not data:
            raise ValueError("empty_file")

        text = data.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        headers = list(reader.fieldnames or [])[: self.MAX_COLS]
        data_rows = []
        for row in reader:
            data_rows.append({k: row.get(k, "") for k in headers})
            if len(data_rows) >= self.MAX_ROWS:
                break
        data_rows, warnings = self._sanitize_rows(data_rows)

        preview = data_rows[:10]
        return {
            "columns": list(headers),
            "preview": preview,
            "total_rows": len(data_rows),
            "warnings": warnings,
            "import_token": self._generate_import_token(),
            "_rows": data_rows,
        }

    async def parse_text(self, data: bytes, delimiter: Optional[str] = None) -> dict:
        self._check_file_size(data)
        if not data:
            raise ValueError("empty_file")
        auto_delimiter = "\t" if b"\t" in data else ","
        return await self.parse_csv(data, delimiter=delimiter or auto_delimiter)

    async def parse_file(self, filename: str, data: bytes) -> dict:
        lower = filename.lower()
        if lower.endswith(".xlsx") or lower.endswith(".xls"):
            return await self.parse_excel(data)
        if lower.endswith(".csv"):
            return await self.parse_csv(data)
        return await self.parse_text(data)
