from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.db_connection import DBConnection
from src.services.db_connect_service import DBConnectionService, _validate_select_only, named_query_parameters


OutputName = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Parameter = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")]


class ReconciliationLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str = Field(min_length=1, max_length=36)
    sql: str = Field(min_length=1, max_length=20000)
    bindings: dict[Parameter, OutputName] = Field(min_length=1, max_length=16)

    @field_validator("sql")
    @classmethod
    def validate_sql(cls, sql: str) -> str:
        _validate_select_only(sql)
        return sql

    @model_validator(mode="after")
    def validate_bindings(self):
        if named_query_parameters(self.sql) != set(self.bindings):
            raise ValueError("查詢參數對應須與 SQL 中的具名參數一致")
        return self


class ReconciliationCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Label
    left_variable: OutputName
    right_source: Literal["workflow", "database"]
    right_field: Label
    compare_as: Literal["text", "number"] = "text"


class ReconciliationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lookup: ReconciliationLookup | None = None
    checks: list[ReconciliationCheck] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_checks(self):
        labels = {check.label for check in self.checks}
        if len(labels) != len(self.checks):
            raise ValueError("對帳欄位名稱不得重複")
        if any(check.right_source == "database" for check in self.checks) != (self.lookup is not None):
            raise ValueError("資料庫欄位比對須設定唯讀查詢")
        return self

    def required_outputs(self) -> set[str]:
        names = {check.left_variable for check in self.checks}
        names.update(check.right_field for check in self.checks if check.right_source == "workflow")
        if self.lookup:
            names.update(self.lookup.bindings.values())
        return names


def _compare(left_value: str, right_value: str, compare_as: str) -> bool:
    if compare_as == "text":
        return left_value == right_value
    try:
        left = Decimal(left_value)
        right = Decimal(right_value)
    except InvalidOperation as exc:
        raise ValueError("對帳資料無法轉成數值") from exc
    if not left.is_finite() or not right.is_finite():
        raise ValueError("對帳資料需要有限數值")
    return left == right


async def evaluate_reconciliation(
    config: dict, outputs: dict[str, str], sessions: async_sessionmaker[AsyncSession],
) -> dict:
    try:
        settings = ReconciliationSettings.model_validate(config)
    except ValueError:
        return {"status": "error", "message": "交易對帳設定無效", "checks": []}
    try:
        if settings.required_outputs() - outputs.keys():
            raise ValueError("缺少對帳所需的流程變數")
        row = {}
        if lookup := settings.lookup:
            async with sessions() as session:
                connection = await session.get(DBConnection, lookup.connection_id)
                if connection is None:
                    raise ValueError("找不到對帳資料庫連線")
                connection_string = connection.connection_string
            bindings = {parameter: outputs[name] for parameter, name in lookup.bindings.items()}
            result = await DBConnectionService().fetch_test_rows(connection_string, lookup.sql, 1, bindings)
            row = result["rows"][0]
    except ValueError as exc:
        return {"status": "error", "message": str(exc), "checks": []}

    checks = []
    for check in settings.checks:
        left = outputs[check.left_variable]
        values = outputs if check.right_source == "workflow" else row
        right = values.get(check.right_field)
        error = None
        try:
            if right is None or isinstance(right, bytes) or len(str(right)) > 4096:
                raise ValueError("缺少對應欄位，或欄位值超出長度限制")
            matched = _compare(left, str(right), check.compare_as)
        except ValueError as exc:
            matched = False
            error = str(exc)
        checks.append({"label": check.label, "matched": matched, "left": left[:4096],
                       "right": str(right) if error is None else None, "error": error})
    return {"status": "passed" if all(check["matched"] for check in checks) else "failed", "checks": checks}
