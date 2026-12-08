"""An error a route answers with its own status and code, and the answer it gives.

Several domain modules (Cloud mixes, recipes, storage modes, Lucy's proposals) refuse with a
machine-readable `code`, a sentence for the member, an HTTP `status` and sometimes extra fields
the page reads. They share this base, and their routes turn one into a response with `refusal`.
"""

from __future__ import annotations

from typing import Any


class CodedError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra


def refusal(error: CodedError) -> Any:
    """The `HTTPException` a route raises for `error`: its status, and its code, message and
    extra fields as the detail."""
    from fastapi import HTTPException

    return HTTPException(
        status_code=error.status,
        detail={"code": error.code, "message": error.message, **error.extra},
    )


def refuse(status: int, code: str, message: str, **extra: Any) -> Any:
    """The same answer for a route that refuses without a domain error to hand."""
    return refusal(CodedError(code, message, status, **extra))
