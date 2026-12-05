from pydantic import BaseModel, Field, ConfigDict

class BigQueryExecutionConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    maximum_bytes_billed: int = Field(default=100_000_000, gt=0)
    timeout_seconds: float = Field(default=10.0,gt=0)
    max_results: int = Field(default=100, gt=0)
    max_payload_bytes: int = Field(default=100_000, ge=2)
