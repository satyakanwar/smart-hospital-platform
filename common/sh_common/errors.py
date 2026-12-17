"""Error taxonomy (case study section 7.9) and a consistent error response format."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace
from starlette.exceptions import HTTPException as StarletteHTTPException

from .context import get_correlation_id

log = logging.getLogger(__name__)


class AppError(Exception):
    code = "INTERNAL_ERROR"
    status = 500

    def __init__(self, message: str = "", *, code: str | None = None, status: int | None = None,
                 details: Any = None) -> None:
        super().__init__(message or self.__class__.__name__)
        self.message = message or self.code
        if code:
            self.code = code
        if status:
            self.status = status
        self.details = details


class NotFound(AppError):
    code, status = "NOT_FOUND", 404


class Conflict(AppError):
    code, status = "DB_CONFLICT", 409


class ValidationFailed(AppError):
    code, status = "VALIDATION_ERROR", 422


class BusinessRuleViolation(AppError):
    code, status = "BUSINESS_RULE", 422


class Unauthorized(AppError):
    code, status = "AUTH_INVALID", 401


class Forbidden(AppError):
    code, status = "AUTH_FORBIDDEN", 403


class DependencyUnavailable(AppError):
    code, status = "DEP_UNAVAILABLE", 503


class DependencyTimeout(AppError):
    code, status = "DEP_TIMEOUT", 504


class ConfigError(AppError):
    code, status = "CONFIG_ERROR", 500


class GuardrailBlocked(AppError):
    code, status = "GUARDRAIL_BLOCKED", 422


def _body(code: str, message: str, details: Any = None) -> dict:
    body = {"error": {"code": code, "message": message, "correlation_id": get_correlation_id()}}
    if details is not None:
        body["error"]["details"] = details
    return body


def _record(code: str, exc: Exception | None = None) -> None:
    span = trace.get_current_span()
    if span and span.is_recording():
        span.set_attribute("error.code", code)
        if exc is not None:
            span.record_exception(exc)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        _record(exc.code, exc if exc.status >= 500 else None)
        level = logging.ERROR if exc.status >= 500 else logging.INFO
        log.log(level, "request.error", extra={"error_code": exc.code, "status": exc.status})
        return JSONResponse(status_code=exc.status, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        _record("VALIDATION_ERROR")
        # Field locations and types only, never the submitted values.
        details = [{"loc": e.get("loc"), "type": e.get("type"), "msg": e.get("msg")} for e in exc.errors()]
        return JSONResponse(status_code=422, content=_body("VALIDATION_ERROR", "Invalid request", details))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {401: "AUTH_INVALID", 403: "AUTH_FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(
            exc.status_code, "HTTP_ERROR")
        return JSONResponse(status_code=exc.status_code, content=_body(code, str(exc.detail)))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        _record("INTERNAL_ERROR", exc)
        log.exception("request.unhandled", extra={"error_code": "INTERNAL_ERROR"})
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "Unexpected error"))
