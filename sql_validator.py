from sqlglot import parse, exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.optimizer.scope import traverse_scope
from sql_validator_model import SQLValidationResult
from exceptions import SQLValidationError



class SQLValidator:

    def __init__(self, allowed_tables: set[str], allowed_functions: set[str]):
            self._allowed_tables = frozenset(allowed_tables)
            self._allowed_functions = frozenset(name.upper() for name in allowed_functions)


    def _validate_functions(self, parsed_statement: exp.Expression) -> None:

        for function in parsed_statement.find_all(exp.Func):

            if isinstance(function.parent, exp.Dot):
                raise SQLValidationError(
                    "UNSUPPORTED_FUNCTION",
                    "Qualified function calls are not permitted."
                )

            if isinstance(function, exp.Anonymous):
                raise SQLValidationError(
                    "UNSUPPORTED_FUNCTION",
                    f"Unrecognized function '{function.name}' is not permitted."
                )

            function_name = function.sql_name().upper()

            if function_name not in self._allowed_functions:
                raise SQLValidationError(
                    "UNAUTHORIZED_FUNCTION",
                    f"Function '{function_name}' is not authorized."
                )

    def _validate_statement(self, sql: str) -> exp.Expression:

        if not sql.strip():
            raise SQLValidationError(
                "EMPTY_SQL",
                "No SQL statement provided."
            )

        try:
            statements = parse(sql, read="bigquery")

        except (ParseError, TokenError) as e:
            raise SQLValidationError(
                "INVALID_SQL",
                "SQL could not be parsed."
            ) from e

        if not statements or all(stmt is None for stmt in statements):
            raise SQLValidationError(
                "EMPTY_SQL",
                "No SQL statement provided."
            )

        if len(statements) > 1:
            raise SQLValidationError(
                "MULTIPLE_STATEMENTS",
                "Only one SQL statement is permitted."
            )

        if not isinstance(
            statements[0],
            (exp.Select, exp.Union, exp.Intersect, exp.Except)
        ):
            raise SQLValidationError(
                "UNSUPPORTED_STATEMENT",
                "Only read-only SELECT queries are permitted."
            )

        return statements[0]

    def _extract_tables(self, parsed_statement: exp.Expression) -> set[str]:

        all_tables = set()

        for scope in traverse_scope(parsed_statement):

            # Reject unsupported scope expressions
            if not isinstance(
                scope.expression,
                (exp.Select, exp.Union, exp.Intersect, exp.Except)
            ):
                raise SQLValidationError(
                    "UNSUPPORTED_SOURCE",
                    f"Unsupported scope: {type(scope.expression).__name__}"
                )

            for source in scope.sources.values():

                if isinstance(source, exp.Table):

                    # Reject table-valued functions
                    if not isinstance(source.this, exp.Identifier):
                        raise SQLValidationError(
                            "UNSUPPORTED_SOURCE",
                            "Table-valued functions are not permitted."
                        )

                    # Ensure fully qualified table names
                    if not all([source.catalog, source.db, source.name]):
                        raise SQLValidationError(
                            "UNQUALIFIED_TABLE",
                            f"Table '{source.name}' must be fully qualified as project.dataset.table"
                        )

                    qualified_table = (
                        f"{source.catalog}.{source.db}.{source.name}"
                    )

                    all_tables.add(qualified_table)

        return all_tables

    def _validate_tables(self, requested_tables: set[str]) -> None:
        unauthorized = requested_tables - self._allowed_tables

        if unauthorized:
            tables_list = ", ".join(sorted(unauthorized))
            raise SQLValidationError("UNAUTHORIZED_TABLE", f"Tables '{tables_list}' do not have authorization to be queried")

    def validate(self, sql: str)->SQLValidationResult:

        try:
            parsed_statement = self._validate_statement(sql)
            all_tables = self._extract_tables(parsed_statement)
            self._validate_tables(all_tables)
            self._validate_functions(parsed_statement)

        except SQLValidationError as e:
            return SQLValidationResult(
                        valid=False,
                        error_code=e.error_code,
                        message=str(e)
                        )

        return SQLValidationResult(
            valid=True,
            error_code=None,
            message=None
        )


if __name__ == "__main__":

    from sql_validation_config import (ALLOWED_TABLES,ALLOWED_FUNCTIONS)

    validator = SQLValidator(ALLOWED_TABLES,ALLOWED_FUNCTIONS)


    print(validator.validate("SELECT * FROM gen-lang-client-0597630202.laundry_reconciliation_v3.payments"))
    print(validator.validate("SELECT FROM"))
    print(validator.validate("SELECT * FROM EXTERNAL_QUERY('connection_id', 'SELECT * FROM orders')"))
    print(validator.validate("SELECT project.dataset.custom_function(10)"))
