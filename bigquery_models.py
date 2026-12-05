from typing import Any, Literal
from pydantic import BaseModel, Field


class BigQueryExecutionResult(BaseModel):
    success: bool
    records: list[dict[str, Any]] = Field(default_factory=list)
    total_rows: int | None = None
    returned_rows: int = Field(default=0, ge=0)
    truncated: bool = False
    error_code: str | None = None
    message: str | None = None
    payload_bytes: int = Field(default=0, ge=0)
    truncation_reason: Literal[
    "ROW_LIMIT",
    "PAYLOAD_LIMIT"
        ] | None = None