from google.cloud import bigquery
from sql_validator import SQLValidator
from bigquery_config import BigQueryExecutionConfig
from bigquery_models import BigQueryExecutionResult
from exceptions import BigQueryExecutionError
from concurrent.futures import TimeoutError
from time import perf_counter
import json
from typing import Any
from datetime import date, datetime, time
from decimal import Decimal
import logging
from google.api_core.exceptions import (
    GoogleAPICallError,
    BadRequest,
    Forbidden,
    NotFound,
    TooManyRequests,
    ServiceUnavailable,
    InternalServerError,
    Unauthorized
)

logger = logging.getLogger(__name__)

class BigQueryService:

    def __init__(self, client: bigquery.Client, validator: SQLValidator, config: BigQueryExecutionConfig):
        self._client = client
        self._validator = validator
        self._config = config

    def _handle_api_error(self, error: GoogleAPICallError) -> BigQueryExecutionResult:

        reasons = {
            item.get("reason")
            for item in error.errors
            if isinstance(item, dict) and item.get("reason")
        }

        if error.reason:
            reasons.add(error.reason)

        if "bytesBilledLimitExceeded" in reasons:
            error_code = "QUERY_COST_EXCEEDED"
            message = "Query exceeds the configured billing limit."

        elif "quotaExceeded" in reasons:
            error_code = "QUOTA_EXCEEDED"
            message = "BigQuery quota has been exceeded."

        elif (
            "rateLimitExceeded" in reasons
            or isinstance(error, TooManyRequests)
        ):
            error_code = "RATE_LIMIT_EXCEEDED"
            message = "BigQuery request rate limit exceeded."

        elif "billingNotEnabled" in reasons:
            error_code = "BILLING_NOT_ENABLED"
            message = "The requested operation requires billing."

        elif reasons.intersection({
            "backendError",
            "internalError",
            "jobBackendError",
            "jobInternalError"
        }):
            error_code = "SERVICE_UNAVAILABLE"
            message = "BigQuery encountered an internal service error."

        elif isinstance(error, Unauthorized):
            error_code = "AUTHENTICATION_FAILED"
            message = "BigQuery authentication failed."

        elif isinstance(error, Forbidden):
            error_code = "PERMISSION_DENIED"
            message = "Permission denied for the requested operation."

        elif isinstance(error, NotFound):
            error_code = "RESOURCE_NOT_FOUND"
            message = "A requested BigQuery resource was not found."

        elif "invalidQuery" in reasons:
            error_code = "QUERY_INVALID"
            message = "BigQuery could not validate the SQL query."

        elif isinstance(error, BadRequest):
            error_code = "INVALID_REQUEST"
            message = "BigQuery rejected the request."

        elif isinstance(
            error, (ServiceUnavailable, InternalServerError)
        ):
            error_code = "SERVICE_UNAVAILABLE"
            message = "BigQuery encountered a service error."

        else:
            error_code = "BIGQUERY_API_ERROR"
            message = "An unexpected BigQuery API failure occurred."

        logger.error(
            "bigquery_api_failed",
            extra={
                "error_code": error_code,
                "google_error_reasons": sorted(reasons),
                "exception_type": type(error).__name__
            }
        )

        return BigQueryExecutionResult(
            success=False,
            error_code=error_code,
            message=message
        )

    @staticmethod
    def _serialize_value(value: Any) -> str:

        if isinstance(value, Decimal):
            return str(value)

        if isinstance(value, (date, datetime, time)):
            return value.isoformat()

        raise TypeError(
            f"Unsupported data type: {type(value).__name__}"
        )

    def _collect_records(self,rows: bigquery.table.RowIterator) -> tuple[list[dict[str, Any]], int, bool]:

        records = []
        payload_bytes = 2
        payload_limited = False

        for row in rows:

            try:
                serialized = json.dumps(
                    dict(row),
                    default=self._serialize_value,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False
                )

                row_bytes = len(serialized.encode("utf-8"))

            except (TypeError, ValueError, OverflowError) as e:
                raise BigQueryExecutionError(
                    "SERIALIZATION_ERROR",
                    "Query result contains unsupported data."
                ) from e

            separator_bytes = 1 if records else 0

            prospective_bytes = (
                payload_bytes + row_bytes + separator_bytes
            )

            if prospective_bytes > self._config.max_payload_bytes:
                payload_limited = True
                break

            records.append(json.loads(serialized))

            payload_bytes = prospective_bytes

            if len(records) >= self._config.max_results:
                break

        return records, payload_bytes, payload_limited

    def _estimate_query_bytes(self, sql: str) -> int| None:
            job_config = bigquery.QueryJobConfig(
                    dry_run=True,
                    use_query_cache=False
            )

            query_job = self._client.query(
                sql,
                job_config=job_config
            )

            return query_job.total_bytes_processed

    def _execute_query(self, query_job: bigquery.QueryJob) -> bigquery.table.RowIterator:

        try:
            return query_job.result(
                timeout=self._config.timeout_seconds,
                max_results=self._config.max_results
            )

        except TimeoutError as e:

            try:
                query_job.cancel()

            except (GoogleAPICallError, TimeoutError):
                logger.exception(
                    "BigQuery cancellation failed",
                    extra={"job_id": query_job.job_id}
                )

            raise BigQueryExecutionError(
                "QUERY_TIMEOUT",
                "Query exceeded the configured waiting timeout."
            ) from e

    def _submit_query(self, sql: str) -> bigquery.QueryJob:

        job_config = bigquery.QueryJobConfig(
            maximum_bytes_billed=self._config.maximum_bytes_billed
        )

        return self._client.query(
            sql,
            job_config=job_config
        )

    def _log_execution_failure(self,result: BigQueryExecutionResult,start_time: float,
    estimated_bytes: int | None,query_job: bigquery.QueryJob | None) -> None:

        logger.warning(
            "bigquery_query_failed",
            extra={
                "job_id": query_job.job_id if query_job is not None else None,
                "estimated_bytes": estimated_bytes,
                "latency_ms": round(
                    (perf_counter() - start_time) * 1000, 2
                ),
                "status": "failure",
                "error_code": result.error_code
            }
        )

    def execute(self, sql: str) -> BigQueryExecutionResult:

        start_time = perf_counter()

        query_job = None
        estimated_bytes = None
        result = None

        try:
            sql_val_result = self._validator.validate(sql)

            if not sql_val_result.valid:
                result = BigQueryExecutionResult(
                    success=False,
                    error_code=sql_val_result.error_code,
                    message=sql_val_result.message
                )
                return result

            estimated_bytes = self._estimate_query_bytes(sql)

            if estimated_bytes is None:
                result = BigQueryExecutionResult(
                    success=False,
                    error_code="COST_ESTIMATE_UNAVAILABLE",
                    message="Estimated bytes unavailable"
                )
                return result

            if estimated_bytes > self._config.maximum_bytes_billed:
                result = BigQueryExecutionResult(
                    success=False,
                    error_code="QUERY_COST_EXCEEDED",
                    message=(
                        f"Estimated bytes is {estimated_bytes} "
                        f"and the limit is "
                        f"{self._config.maximum_bytes_billed}"
                    )
                )
                return result

            query_job = self._submit_query(sql)
            rows = self._execute_query(query_job)

            total_rows = rows.total_rows

            if total_rows is None:
                raise BigQueryExecutionError(
                    "RESULT_COUNT_UNAVAILABLE",
                    "Total query result count is unavailable."
                )

            records, payload_bytes, payload_limited = (
                self._collect_records(rows)
            )

            returned_rows = len(records)

            truncated = payload_limited or total_rows > returned_rows

            if payload_limited:
                truncation_reason = "PAYLOAD_LIMIT"

            elif truncated:
                truncation_reason = "ROW_LIMIT"

            else:
                truncation_reason = None

            result = BigQueryExecutionResult(
                success=True,
                records=records,
                total_rows=total_rows,
                returned_rows=returned_rows,
                truncated=truncated,
                payload_bytes=payload_bytes,
                truncation_reason=truncation_reason
                )

            logger.info(
                "bigquery_query_completed",
                extra={
                    "job_id": query_job.job_id,
                    "estimated_bytes": estimated_bytes,
                    "total_bytes_processed": query_job.total_bytes_processed,
                    "total_bytes_billed": query_job.total_bytes_billed,
                    "cache_hit": query_job.cache_hit,
                    "latency_ms": round(
                        (perf_counter() - start_time) * 1000, 2
                    ),
                    "total_rows": total_rows,
                    "returned_rows": returned_rows,
                    "truncated": truncated,
                    "status": "success",
                    "payload_bytes": payload_bytes,
                    "truncation_reason": truncation_reason
                }
            )

            return result

        except BigQueryExecutionError as e:
            result = BigQueryExecutionResult(
                success=False,
                error_code=e.error_code,
                message=str(e)
            )
            return result

        except GoogleAPICallError as e:
            result = self._handle_api_error(e)
            return result

        finally:
            if result is not None and not result.success:
                self._log_execution_failure(
                    result,
                    start_time,
                    estimated_bytes,
                    query_job
                )
