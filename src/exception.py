"""Domain exception hierarchy for CraftiPy."""

from typing import Optional


class CraftiPyError(Exception):
    """Base exception for CraftiPy."""

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        details: Optional[dict] = None,
    ):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class RateLimitExceededError(CraftiPyError):
    """HTTP 429 — rate limit exceeded."""

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        retry_after: float = 0.0,
        limit_type: str = "rpm",
    ):
        self.retry_after = retry_after
        self.limit_type = limit_type
        super().__init__(
            message=message,
            status_code=429,
            details={"retry_after": retry_after, "limit_type": limit_type},
        )


class ASTParseError(CraftiPyError):
    """HTTP 422 — failed to parse a backend .py file."""

    def __init__(self, filename: str, lineno: Optional[int] = None):
        self.filename = filename
        self.lineno = lineno
        message = f"Syntax error in {filename}" + (
            f" at line {lineno}" if lineno is not None else ""
        )
        super().__init__(
            message=message,
            status_code=422,
            details={"filename": filename, "lineno": lineno},
        )


class GenerationValidationError(CraftiPyError):
    """HTTP 422 — generated files failed validation."""

    def __init__(self, violations: list[str]):
        self.violations = violations
        message = "Generation validation failed: " + "; ".join(violations)
        super().__init__(
            message=message,
            status_code=422,
            details={"violations": violations},
        )
