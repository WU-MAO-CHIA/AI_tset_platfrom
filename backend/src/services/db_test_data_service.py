from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from robot.utils import normalize
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.db_connection import DBConnection
from src.services.db_connect_service import DBConnectionService, _validate_select_only


ColumnName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
VariableName = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=100, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
]


class DBTestDataSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str = Field(min_length=1, max_length=36)
    sql: str = Field(min_length=1, max_length=20000)
    column_variables: dict[ColumnName, VariableName] = Field(min_length=1, max_length=25)
    row_limit: int = Field(default=10, ge=1, le=30)

    @model_validator(mode="after")
    def validate_mapping(self):
        _validate_select_only(self.sql)
        names = {normalize(name, ignore="_") for name in self.column_variables.values()}
        if "" in names or len(names) != len(self.column_variables):
            raise ValueError("Robot Framework 變數名稱必須唯一且至少含有一個英數字元")
        return self


async def resolve_connection(session: AsyncSession, source: DBTestDataSource) -> str:
    connection = await session.get(DBConnection, source.connection_id)
    if connection is None:
        raise ValueError("找不到動態測資的資料庫連線")
    return connection.connection_string


async def fetch_variables(source: DBTestDataSource, connection_string: str) -> list[dict[str, str]]:
    query = await DBConnectionService().fetch_test_rows(connection_string, source.sql, source.row_limit)
    if source.column_variables.keys() - set(query["columns"]):
        raise ValueError("動態測資查詢未回傳所有對應欄位")

    mapped_rows = []
    for row in query["rows"]:
        variables = {}
        for column, variable in source.column_variables.items():
            value = row[column]
            if isinstance(value, bytes):
                raise ValueError("動態測資欄位需為文字、數字或 NULL")
            value = "" if value is None else str(value)
            if len(value) > 4096:
                raise ValueError("動態測資欄位超過 4096 字元")
            variables[variable] = value
        mapped_rows.append(variables)
    return mapped_rows
