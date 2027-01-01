"""Errors as RFC 9457 problem details (`application/problem+json`).

Every error response has the same shape, so a client can handle them generically:

    {"type": "about:blank", "title": "Not Found", "status": 404,
     "detail": "earthquake not found", "instance": "/v1/quakes/99"}

Validation errors add an `errors` list with the location and message of each problem.
The submitted values are deliberately left out: FastAPI's default echoes them back, which
returned rejected passwords in the response body.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

log = logging.getLogger(__name__)

MEDIA_TYPE = "application/problem+json"


class FieldError(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """An RFC 9457 problem details object."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    errors: list[FieldError] | None = None


def problem(
    request: Request,
    status: int,
    detail: str,
    *,
    headers: dict[str, str] | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    body = Problem(
        title=HTTPStatus(status).phrase,
        status=status,
        detail=detail,
        instance=request.url.path,
        errors=[FieldError(**e) for e in errors] if errors is not None else None,
    )
    return JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status,
        media_type=MEDIA_TYPE,
        headers=headers,
    )


async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    return problem(request, exc.status_code, detail, headers=getattr(exc, "headers", None))


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {"loc": list(e.get("loc", ())), "msg": e.get("msg", "invalid"), "type": e.get("type", "")}
        for e in exc.errors()
    ]
    return problem(request, 422, "the request is not valid", errors=errors)


async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return problem(request, 500, "an unexpected error occurred")


def install(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, unhandled_error)


def _response(description: str, example_status: int, example_detail: str) -> dict:
    return {
        "description": description,
        "content": {
            MEDIA_TYPE: {
                "schema": Problem.model_json_schema(),
                "example": {
                    "type": "about:blank",
                    "title": HTTPStatus(example_status).phrase,
                    "status": example_status,
                    "detail": example_detail,
                    "instance": "/v1/...",
                },
            }
        },
    }


# Reusable OpenAPI response entries, so /docs shows every error an endpoint can return.
UNAUTHORIZED = {401: _response("Missing, invalid or expired credentials", 401, "not signed in")}
NOT_FOUND = {404: _response("The resource does not exist", 404, "earthquake not found")}
CONFLICT = {
    409: _response(
        "The request conflicts with the current state",
        409,
        "at most 10 active keys; revoke one first",
    )
}
INVALID = {422: _response("A parameter or the body is not valid", 422, "the request is not valid")}
RATE_LIMITED = {
    429: {
        **_response(
            "Rate limit exceeded; see Retry-After",
            429,
            "rate limit exceeded (anon_minute); retry later",
        ),
        "headers": {
            "Retry-After": {
                "description": "Seconds until a request will fit",
                "schema": {"type": "integer"},
            },
        },
    }
}
