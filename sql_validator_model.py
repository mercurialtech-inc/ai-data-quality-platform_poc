from pydantic import BaseModel

class SQLValidationResult(BaseModel):
    valid: bool
    error_code: str | None = None
    message: str | None = None