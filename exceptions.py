class ApplicationError(Exception):

    def __init__(self, error_code: str, message: str):
        self.error_code = error_code
        super().__init__(message)


class SQLValidationError(ApplicationError):
    pass


class BigQueryExecutionError(ApplicationError):
    pass