from fastapi import HTTPException, status


class AppError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code


class NotFoundError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("not_found", message, details, status.HTTP_404_NOT_FOUND)


class ConflictError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("conflict", message, details, status.HTTP_409_CONFLICT)


class InvalidExtractionError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("invalid_extraction_schema", message, details, status.HTTP_422_UNPROCESSABLE_ENTITY)


class InvalidDecisionDateError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("invalid_decision_date", message, details, status.HTTP_422_UNPROCESSABLE_ENTITY)


class InvalidQueryError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("invalid_query", message, details, status.HTTP_422_UNPROCESSABLE_ENTITY)


class UnparsableMemoryDocumentError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("unparsable_memory_document", message, details, status.HTTP_409_CONFLICT)


class InvalidRebuildNamespaceError(AppError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__("rebuild_validation_failed", message, details, status.HTTP_409_CONFLICT)


def http_error(code: str, message: str, status_code: int, details: dict | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message, "details": details or {}},
    )
