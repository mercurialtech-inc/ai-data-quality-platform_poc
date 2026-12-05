import pytest
from unittest.mock import Mock, MagicMock
from concurrent.futures import TimeoutError

from google.cloud import bigquery
from google.api_core.exceptions import (
    GoogleAPICallError,
    InternalServerError,
    Forbidden,
    BadRequest,
    NotFound,
    ServiceUnavailable,
    Unauthorized,
    TooManyRequests
)

from bigquery_service import BigQueryService
from bigquery_config import BigQueryExecutionConfig
from sql_validator import SQLValidator
from sql_validator_model import SQLValidationResult
import json
from decimal import Decimal
from datetime import date, datetime, timezone


# ============================================================
# Fixtures and helper functions
# ============================================================

@pytest.fixture
def service_setup():

    client = Mock(spec=bigquery.Client)
    validator = Mock(spec=SQLValidator)

    validator.validate.return_value = SQLValidationResult(
        valid=True
    )

    config = BigQueryExecutionConfig()

    service = BigQueryService(
        client,
        validator,
        config
    )

    return service, client, validator, config


def configure_query_jobs(
    client,
    estimated_bytes,
    total_rows=0,
    records=None
):
    dry_run_job = Mock()
    dry_run_job.total_bytes_processed = estimated_bytes

    query_job = Mock()
    query_job.job_id = "test-job-001"

    rows = MagicMock()
    rows.total_rows = total_rows

    rows.__iter__.return_value = iter(
        records if records is not None else []
    )

    query_job.result.return_value = rows

    client.query.side_effect = [
        dry_run_job,
        query_job
    ]

    return query_job, rows


# ============================================================
# 1. BigQuery API error classification — 7 tests
# ============================================================

@pytest.mark.parametrize(
    "exception_class, reason, expected_error_code",
    [
        (
            InternalServerError,
            "bytesBilledLimitExceeded",
            "QUERY_COST_EXCEEDED"
        ),
        (
            Forbidden,
            "accessDenied",
            "PERMISSION_DENIED"
        ),
        (
            Forbidden,
            "quotaExceeded",
            "QUOTA_EXCEEDED"
        ),
        (
            Forbidden,
            "rateLimitExceeded",
            "RATE_LIMIT_EXCEEDED"
        ),
        (
            BadRequest,
            "invalidQuery",
            "QUERY_INVALID"
        ),
        (
            NotFound,
            "notFound",
            "RESOURCE_NOT_FOUND"
        ),
        (
            ServiceUnavailable,
            "backendError",
            "SERVICE_UNAVAILABLE"
        )
    ]
)
def test_bigquery_api_errors(
    service_setup,
    exception_class,
    reason,
    expected_error_code
):
    service, client, validator, config = service_setup

    client.query.side_effect = exception_class(
        "Simulated BigQuery failure",
        errors=[{"reason": reason}]
    )

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == expected_error_code
    assert result.records == []

    validator.validate.assert_called_once_with("SELECT 1")
    client.query.assert_called_once()


# ============================================================
# 2. SQL validation failure — 1 test
# ============================================================

def test_invalid_sql_prevents_execution(service_setup):

    service, client, validator, config = service_setup

    validator.validate.return_value = SQLValidationResult(
        valid=False,
        error_code="UNAUTHORIZED_TABLE",
        message="Table is not authorized."
    )

    sql = "SELECT * FROM unauthorized_table"

    result = service.execute(sql)

    assert result.success is False
    assert result.error_code == "UNAUTHORIZED_TABLE"
    assert result.message == "Table is not authorized."
    assert result.records == []

    validator.validate.assert_called_once_with(sql)
    client.query.assert_not_called()


# ============================================================
# 3. Dry-run cost enforcement — 2 tests
# ============================================================

@pytest.mark.parametrize(
    "estimated_bytes, expected_error",
    [
        (None, "COST_ESTIMATE_UNAVAILABLE"),
        (100_000_001, "QUERY_COST_EXCEEDED")
    ]
)
def test_cost_enforcement(
    service_setup,
    estimated_bytes,
    expected_error
):
    service, client, validator, config = service_setup

    dry_run_job = Mock()
    dry_run_job.total_bytes_processed = estimated_bytes

    client.query.return_value = dry_run_job

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == expected_error
    assert result.records == []

    client.query.assert_called_once()

    dry_run_config = client.query.call_args.kwargs[
        "job_config"
    ]

    assert dry_run_config.dry_run is True
    assert dry_run_config.use_query_cache is False


# ============================================================
# 4. Successful execution and result limits — 4 tests
# ============================================================

@pytest.mark.parametrize(
    "estimated_bytes, total_rows, returned_rows, truncated",
    [
        (0, 0, 0, False),
        (100_000_000, 1, 1, False),
        (50_000, 100, 100, False),
        (50_000, 810, 100, True)
    ]
)
def test_successful_execution(
    service_setup,
    estimated_bytes,
    total_rows,
    returned_rows,
    truncated
):
    service, client, validator, config = service_setup

    records = [
        {"transaction_id": i, "amount": 10}
        for i in range(returned_rows)
    ]

    query_job, rows = configure_query_jobs(
        client,
        estimated_bytes,
        total_rows,
        records
    )

    sql = "SELECT 1"

    result = service.execute(sql)

    assert result.success is True
    assert result.error_code is None
    assert result.message is None

    assert result.records == records
    assert result.total_rows == total_rows
    assert result.returned_rows == returned_rows
    assert result.truncated is truncated

    validator.validate.assert_called_once_with(sql)

    assert client.query.call_count == 2

    dry_run_call = client.query.call_args_list[0]
    execution_call = client.query.call_args_list[1]

    # Verify the same SQL was used throughout
    assert dry_run_call.args[0] == sql
    assert execution_call.args[0] == sql

    dry_run_config = dry_run_call.kwargs["job_config"]
    execution_config = execution_call.kwargs["job_config"]

    # Verify dry-run configuration
    assert dry_run_config.dry_run is True
    assert dry_run_config.use_query_cache is False

    # Verify actual query execution configuration
    assert execution_config.dry_run is not True

    assert (
        execution_config.maximum_bytes_billed
        == config.maximum_bytes_billed
    )

    # Verify result limits and timeout
    query_job.result.assert_called_once_with(
        timeout=config.timeout_seconds,
        max_results=config.max_results
    )

    # Successful queries should not be cancelled
    query_job.cancel.assert_not_called()

    # The service must not close the shared client
    client.close.assert_not_called()


# ============================================================
# 5. Timeout and cancellation — 2 tests
# ============================================================

@pytest.mark.parametrize(
    "cancellation_fails",
    [False, True]
)
def test_query_timeout(
    service_setup,
    cancellation_fails,
    caplog
):
    service, client, validator, config = service_setup

    query_job, rows = configure_query_jobs(
        client,
        estimated_bytes=50_000
    )

    query_job.result.side_effect = TimeoutError(
        "Simulated query timeout"
    )

    if cancellation_fails:
        query_job.cancel.side_effect = ServiceUnavailable(
            "Cancellation service unavailable"
        )
    else:
        query_job.cancel.return_value = True

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == "QUERY_TIMEOUT"
    assert result.records == []
    assert result.returned_rows == 0

    query_job.cancel.assert_called_once()

    assert client.query.call_count == 2

    client.close.assert_not_called()

    if cancellation_fails:
        assert "BigQuery cancellation failed" in caplog.text


# ============================================================
# 6. Query submission failure — 1 test
# ============================================================

def test_query_submission_failure(service_setup):

    service, client, validator, config = service_setup

    dry_run_job = Mock()
    dry_run_job.total_bytes_processed = 50_000

    client.query.side_effect = [
        dry_run_job,
        ServiceUnavailable("Query submission failed")
    ]

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == "SERVICE_UNAVAILABLE"
    assert result.records == []

    assert client.query.call_count == 2

    client.close.assert_not_called()


# ============================================================
# 7. Billing limit exceeded during execution — 1 test
# ============================================================

def test_execution_billing_limit_exceeded(service_setup):

    service, client, validator, config = service_setup

    query_job, rows = configure_query_jobs(
        client,
        estimated_bytes=50_000
    )

    query_job.result.side_effect = InternalServerError(
        "Billing limit exceeded",
        errors=[
            {"reason": "bytesBilledLimitExceeded"}
        ]
    )

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == "QUERY_COST_EXCEEDED"
    assert result.records == []

    assert client.query.call_count == 2

    query_job.cancel.assert_not_called()
    client.close.assert_not_called()


# ============================================================
# 8. Result pagination failure — 1 test
# ============================================================

def test_result_pagination_failure(service_setup):

    service, client, validator, config = service_setup

    query_job, rows = configure_query_jobs(
        client,
        estimated_bytes=50_000,
        total_rows=200
    )

    def failing_iterator():

        yield {"amount": 10}

        raise ServiceUnavailable(
            "Failed to retrieve additional results"
        )

    rows.__iter__.return_value = failing_iterator()

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == "SERVICE_UNAVAILABLE"

    # Partial records must not be returned as successful data
    assert result.records == []
    assert result.returned_rows == 0

    assert client.query.call_count == 2

    client.close.assert_not_called()


# ============================================================
# 9. Additional API errors and structured logging — 6 tests
# ============================================================

@pytest.mark.parametrize(
    "exception_class, reason, expected_error_code",
    [
        (
            Unauthorized,
            None,
            "AUTHENTICATION_FAILED"
        ),
        (
            TooManyRequests,
            None,
            "RATE_LIMIT_EXCEEDED"
        ),
        (
            Forbidden,
            "billingNotEnabled",
            "BILLING_NOT_ENABLED"
        ),
        (
            BadRequest,
            None,
            "INVALID_REQUEST"
        ),
        (
            InternalServerError,
            None,
            "SERVICE_UNAVAILABLE"
        ),
        (
            GoogleAPICallError,
            None,
            "BIGQUERY_API_ERROR"
        )
    ]
)
def test_additional_api_errors(
    service_setup,
    exception_class,
    reason,
    expected_error_code,
    caplog
):
    service, client, validator, config = service_setup

    client.query.side_effect = exception_class(
        "Simulated API failure",
        errors=[{"reason": reason}] if reason else []
    )

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == expected_error_code
    assert result.records == []

    client.query.assert_called_once()

    matching_logs = [
        record
        for record in caplog.records
        if record.getMessage() == "bigquery_api_failed"
    ]

    assert len(matching_logs) == 1

    assert matching_logs[0].error_code == expected_error_code

def test_failure_logging_retains_job_metadata(
    service_setup,
    caplog):

    service, client, validator, config = service_setup

    query_job, rows = configure_query_jobs(
        client,
        estimated_bytes=50_000
    )

    query_job.result.side_effect = TimeoutError(
        "Simulated timeout"
    )

    result = service.execute("SELECT 1")

    matching_logs = [
        record
        for record in caplog.records
        if record.getMessage() == "bigquery_query_failed"
    ]

    assert result.success is False
    assert len(matching_logs) == 1

    log = matching_logs[0]

    assert log.job_id == "test-job-001"
    assert log.estimated_bytes == 50_000
    assert log.error_code == "QUERY_TIMEOUT"
    assert log.status == "failure"
    assert log.latency_ms >= 0


# ============================================================
# Payload size and boundary tests — 7 tests
# ============================================================

@pytest.mark.parametrize(
    "records, limit, expected_count, expected_bytes",
    [
        # Empty result
        ([], 100, 0, 2),

        # Single record fits exactly
        ([{"x": 1}], 9, 1, 9),

        # First record exceeds payload limit
        ([{"x": 1}], 8, 0, 2),

        # Two records fit exactly
        ([{"x": 1}, {"x": 2}], 17, 2, 17),

        # Second record exceeds payload limit
        ([{"x": 1}, {"x": 2}], 16, 1, 9),

        # Unicode character fits exactly
        ([{"x": "é"}], 12, 1, 12),

        # Unicode character exceeds limit
        ([{"x": "é"}], 11, 0, 2)
    ]
)
def test_payload_limits(
    service_setup,
    records,
    limit,
    expected_count,
    expected_bytes
):
    _, client, validator, _ = service_setup

    config = BigQueryExecutionConfig(
        max_payload_bytes=limit
    )

    service = BigQueryService(
        client, validator, config
    )

    configure_query_jobs(
        client,
        estimated_bytes=50_000,
        total_rows=len(records),
        records=records
    )

    result = service.execute("SELECT 1")

    assert result.success is True
    assert result.returned_rows == expected_count
    assert result.total_rows == len(records)
    assert result.payload_bytes == expected_bytes
    assert result.payload_bytes <= limit
    assert result.records == records[:expected_count]

    assert result.truncated == (
        expected_count < len(records)
    )

    expected_reason = (
        "PAYLOAD_LIMIT" if result.truncated else None
    )

    assert result.truncation_reason == expected_reason

    # Verify actual serialized records size
    serialized = json.dumps(
        result.records,
        ensure_ascii=False,
        separators=(",", ":")
    )

    assert len(serialized.encode("utf-8")) == result.payload_bytes


# ============================================================
# Financial and temporal data types — 1 test
# ============================================================

def test_financial_data_serialization(service_setup):

    service, client, validator, config = service_setup

    records = [
        {
            "amount": Decimal("123.456789123456789"),
            "payment_date": date(2026, 11, 20),
            "created_at": datetime(
                2026, 11, 20, 10, 30,
                tzinfo=timezone.utc
            )
        }
    ]

    configure_query_jobs(
        client,
        estimated_bytes=50_000,
        total_rows=1,
        records=records
    )

    result = service.execute("SELECT 1")

    assert result.success is True

    assert result.records == [
        {
            "amount": "123.456789123456789",
            "payment_date": "2026-11-20",
            "created_at": "2026-11-20T10:30:00+00:00"
        }
    ]

    assert result.truncated is False


# ============================================================
# Unsupported data types — 2 tests
# ============================================================

@pytest.mark.parametrize(
    "value",
    [
        b"unsupported binary data",
        float("nan")
    ]
)
def test_unsupported_data_serialization(
    service_setup,
    value
):
    service, client, validator, config = service_setup

    configure_query_jobs(
        client,
        estimated_bytes=50_000,
        total_rows=1,
        records=[{"value": value}]
    )

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == "SERIALIZATION_ERROR"
    assert result.records == []


# ============================================================
# Missing total row count — 1 test
# ============================================================

def test_missing_total_rows(service_setup):

    service, client, validator, config = service_setup

    configure_query_jobs(
        client,
        estimated_bytes=50_000,
        total_rows=None,
        records=[{"amount": 10}]
    )

    result = service.execute("SELECT 1")

    assert result.success is False
    assert result.error_code == "RESULT_COUNT_UNAVAILABLE"
    assert result.records == []


# ============================================================
# Row limit truncation reason — 1 test
# ============================================================

def test_row_limit_truncation_reason(service_setup):

    _, client, validator, _ = service_setup

    config = BigQueryExecutionConfig(
        max_results=2,
        max_payload_bytes=100_000
    )

    service = BigQueryService(
        client, validator, config
    )

    configure_query_jobs(
        client,
        estimated_bytes=50_000,
        total_rows=3,
        records=[
            {"amount": 10},
            {"amount": 20},
            {"amount": 30}
        ]
    )

    result = service.execute("SELECT 1")

    assert result.success is True
    assert result.returned_rows == 2
    assert result.total_rows == 3
    assert result.truncated is True
    assert result.truncation_reason == "ROW_LIMIT"