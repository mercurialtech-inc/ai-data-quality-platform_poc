import pytest

from sql_validator import SQLValidator
from sql_validation_config import ALLOWED_TABLES, ALLOWED_FUNCTIONS


PROJECT = "gen-lang-client-0597630202"
DATASET = "laundry_reconciliation_v3"

PAYMENTS = f"`{PROJECT}.{DATASET}.payments`"
REFUNDS = f"`{PROJECT}.{DATASET}.refunds`"
UNAUTHORIZED = f"`{PROJECT}.{DATASET}.customers`"


@pytest.fixture
def validator():
    return SQLValidator(
        ALLOWED_TABLES,
        ALLOWED_FUNCTIONS
    )


# ============================================================
# 1. All authorized tables — 6 tests
# ============================================================

@pytest.mark.parametrize("table", sorted(ALLOWED_TABLES))
def test_authorized_tables(validator, table):

    result = validator.validate(
        f"SELECT * FROM `{table}`"
    )

    assert result.valid is True
    assert result.error_code is None
    assert result.message is None


# ============================================================
# 2. Valid SQL structures — 12 tests
# ============================================================

@pytest.mark.parametrize(
    "sql",
    [
        # Simple SELECT
        "SELECT 1",

        # SQL comment
        f"SELECT * FROM {PAYMENTS} -- comment",

        # Trailing semicolon
        f"SELECT * FROM {PAYMENTS};",

        # Aggregation
        f"SELECT COUNT(*) FROM {PAYMENTS}",

        # Join
        f"""
        SELECT p.*
        FROM {PAYMENTS} p
        JOIN {REFUNDS} r ON 1 = 1
        """,

        # CTE
        f"""
        WITH payment_data AS (
            SELECT * FROM {PAYMENTS}
        )
        SELECT * FROM payment_data
        """,

        # Multiple dependent CTEs
        f"""
        WITH first_cte AS (
            SELECT * FROM {PAYMENTS}
        ),
        second_cte AS (
            SELECT * FROM first_cte
        )
        SELECT * FROM second_cte
        """,

        # Subquery
        f"""
        SELECT *
        FROM (
            SELECT * FROM {PAYMENTS}
        ) AS p
        """,

        # UNION
        f"""
        SELECT 1 FROM {PAYMENTS}
        UNION ALL
        SELECT 1 FROM {REFUNDS}
        """,

        # INTERSECT
        "SELECT 1 INTERSECT DISTINCT SELECT 1",

        # EXCEPT
        "SELECT 1 EXCEPT DISTINCT SELECT 2",

        # Scalar subquery
        f"""
        SELECT (
            SELECT COUNT(*) FROM {PAYMENTS}
        ) AS payment_count
        """
    ]
)
def test_valid_sql_structures(validator, sql):

    result = validator.validate(sql)

    assert result.valid is True, result.message
    assert result.error_code is None


# ============================================================
# 3. Authorized functions — 8 tests
# ============================================================

@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CEIL(10.5)",
        "SELECT LENGTH('payment')",
        "SELECT SUBSTR('payment', 1, 3)",
        "SELECT SAFE_CAST('10' AS INT64)",
        "SELECT DATE_ADD(DATE '2026-11-01', INTERVAL 1 DAY)",
        "SELECT CURRENT_DATE()",
        "SELECT ROW_NUMBER() OVER (ORDER BY 1)",
        "SELECT CASE WHEN 1 = 1 THEN 10 ELSE 0 END"
    ]
)
def test_authorized_functions(validator, sql):

    result = validator.validate(sql)

    assert result.valid is True, result.message


# ============================================================
# 4. Invalid SQL and multiple statements — 5 tests
# ============================================================

@pytest.mark.parametrize(
    "sql, expected_error",
    [
        (
            "",
            "EMPTY_SQL"
        ),
        (
            "   ",
            "EMPTY_SQL"
        ),
        (
            "SELECT * FROM (",
            "INVALID_SQL"
        ),
        (
            "SELECT 1; SELECT 2",
            "MULTIPLE_STATEMENTS"
        ),
        (
            f"SELECT * FROM {PAYMENTS}; DELETE FROM {PAYMENTS} WHERE TRUE",
            "MULTIPLE_STATEMENTS"
        )
    ]
)
def test_invalid_statements(
    validator,
    sql,
    expected_error
):
    result = validator.validate(sql)

    assert result.valid is False
    assert result.error_code == expected_error
    assert result.message


# ============================================================
# 5. Unauthorized write operations — 7 tests
# ============================================================

@pytest.mark.parametrize(
    "sql",
    [
        f"INSERT INTO {PAYMENTS} VALUES (1)",
        f"UPDATE {PAYMENTS} SET amount = 0 WHERE TRUE",
        f"DELETE FROM {PAYMENTS} WHERE TRUE",
        f"DROP TABLE {PAYMENTS}",
        f"CREATE TABLE {PAYMENTS} AS SELECT 1",
        f"TRUNCATE TABLE {PAYMENTS}",
        f"""
        MERGE {PAYMENTS} AS p
        USING {REFUNDS} AS r
        ON p.transaction_id = r.transaction_id
        WHEN MATCHED THEN DELETE
        """
    ]
)
def test_write_operations_rejected(validator, sql):

    result = validator.validate(sql)

    assert result.valid is False
    assert result.error_code == "UNSUPPORTED_STATEMENT"


# ============================================================
# 6. Unauthorized and unqualified tables — 10 tests
# ============================================================

@pytest.mark.parametrize(
    "sql, expected_error",
    [
        # Unqualified table
        (
            "SELECT * FROM payments",
            "UNQUALIFIED_TABLE"
        ),

        # Partially qualified table
        (
            f"SELECT * FROM {DATASET}.payments",
            "UNQUALIFIED_TABLE"
        ),

        # Unauthorized table in the same dataset
        (
            f"SELECT * FROM {UNAUTHORIZED}",
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized project
        (
            "SELECT * FROM `another-project.dataset.payments`",
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized table in a JOIN
        (
            f"""
            SELECT p.*
            FROM {PAYMENTS} p
            JOIN {UNAUTHORIZED} c ON 1 = 1
            """,
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized table inside a CTE
        (
            f"""
            WITH customer_data AS (
                SELECT * FROM {UNAUTHORIZED}
            )
            SELECT * FROM customer_data
            """,
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized table inside a subquery
        (
            f"""
            SELECT *
            FROM (
                SELECT * FROM {UNAUTHORIZED}
            ) AS c
            """,
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized table in a UNION
        (
            f"""
            SELECT 1 FROM {PAYMENTS}
            UNION ALL
            SELECT 1 FROM {UNAUTHORIZED}
            """,
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized table in a scalar subquery
        (
            f"""
            SELECT (
                SELECT COUNT(*) FROM {UNAUTHORIZED}
            )
            """,
            "UNAUTHORIZED_TABLE"
        ),

        # Unauthorized table inside an EXISTS condition
        (
            f"""
            SELECT *
            FROM {PAYMENTS}
            WHERE EXISTS (
                SELECT 1 FROM {UNAUTHORIZED}
            )
            """,
            "UNAUTHORIZED_TABLE"
        )
    ]
)
def test_table_restrictions(
    validator,
    sql,
    expected_error
):
    result = validator.validate(sql)

    assert result.valid is False
    assert result.error_code == expected_error


# ============================================================
# 7. Unsupported functions and sources — 8 tests
# ============================================================

@pytest.mark.parametrize(
    "sql",
    [
        # Unknown function
        "SELECT custom_function(10)",

        # Qualified user-defined function
        "SELECT project.dataset.custom_function(10)",

        # Built-in function outside our current allowlist
        "SELECT POWER(2, 3)",

        # External data access
        """
        SELECT *
        FROM EXTERNAL_QUERY(
            'connection_id',
            'SELECT * FROM orders'
        )
        """,

        # Table-valued function
        """
        SELECT *
        FROM project.dataset.custom_table_function(10)
        """,

        # Unsupported table source under current policy
        "SELECT * FROM UNNEST([1, 2, 3])",

        # Wildcard table
        f"SELECT * FROM `{PROJECT}.{DATASET}.payments*`",

        # Partition-decorated table
        f"SELECT * FROM `{PROJECT}.{DATASET}.payments$20261101`"
    ]
)
def test_unsupported_functions_and_sources(
    validator,
    sql
):
    result = validator.validate(sql)

    assert result.valid is False, (
        f"Validator incorrectly accepted: {sql}"
    )

    assert result.error_code is not None
    assert result.message