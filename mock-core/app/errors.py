"""Errores como application/problem+json, con el mismo formato que devuelve el CORE real."""

from __future__ import annotations

import logging
from typing import Any

from flask import Flask, g, jsonify, request
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException

log = logging.getLogger("mock_core.errors")


class AppError(Exception):
    status = 500
    code = "INTERNAL_ERROR"
    title = "Internal Server Error"

    def __init__(self, detail: str, *, code: str | None = None, **extra: Any):
        super().__init__(detail)
        self.detail = detail
        self.extra = extra
        if code:
            self.code = code


class BadRequest(AppError):
    status, title, code = 400, "Bad Request", "VALIDATION_ERROR"


class Unauthorized(AppError):
    status, title, code = 401, "Unauthorized", "AUTH_TOKEN_INVALID"


class Forbidden(AppError):
    status, title, code = 403, "Forbidden", "AUTH_FORBIDDEN"


class NotFound(AppError):
    status, title, code = 404, "Not Found", "NOT_FOUND"


class Conflict(AppError):
    status, title, code = 409, "Conflict", "CONFLICT"


class Unprocessable(AppError):
    status, title, code = 422, "Unprocessable Entity", "UNPROCESSABLE"


def problem(status: int, title: str, code: str, detail: str, **extra: Any):
    body = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "code": code,
        "detail": detail,
        "instance": request.path,
        "correlationId": getattr(g, "correlation_id", None),
        **extra,
    }
    resp = jsonify(body)
    resp.status_code = status
    resp.mimetype = "application/problem+json"
    return resp


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def _app_error(e: AppError):
        return problem(e.status, e.title, e.code, e.detail, **e.extra)

    @app.errorhandler(ValidationError)
    def _validation(e: ValidationError):
        errors = [
            {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]} for err in e.errors()
        ]
        return problem(400, "Bad Request", "VALIDATION_ERROR", "La solicitud no es válida.", errors=errors)

    @app.errorhandler(HTTPException)
    def _http(e: HTTPException):
        return problem(e.code or 500, e.name, f"HTTP_{e.code}", e.description or "")

    @app.errorhandler(Exception)
    def _any(e: Exception):
        log.exception("unhandled_error")
        return problem(500, "Internal Server Error", "INTERNAL_ERROR", "Ocurrió un error inesperado.")
