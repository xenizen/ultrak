"""Clear, machine-readable errors.

Every refusal returns a stable code and a plain sentence, so a person reads why and an
agent (such as Claude) can recover without guessing:

    {"code": "version_conflict", "message": "This card changed since you loaded it...", ...}
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

# Fields that exist on a card but cannot be set through the general card update.
MOVE_ONLY_FIELDS = {"column", "lane", "position"}
SERVER_FIELDS = {
    "id",
    "key",
    "number",
    "board_id",
    "source",
    "working_started_at",
    "due_at",
    "left_planning_at",
    "left_working_at",
    "left_reviewing_at",
    "left_deployed_at",
    "deployed_at",
    "risk_marked_at",
    "risk_ended_at",
    "created_at",
    "updated_at",
}


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers
        self.extra = extra


def error_body(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "message": message, **extra}


def card_not_found(card_id: object) -> ApiError:
    return ApiError(404, "card_not_found", f"No card {card_id}.")


def _field_name(loc: tuple[Any, ...]) -> str:
    # loc looks like ("body", "column") or ("query", "version").
    return ".".join(str(p) for p in loc[1:]) or str(loc[0])


def _validation_response(exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    extra_fields = [
        _field_name(e["loc"]) for e in errors if e["type"] == "extra_forbidden" and e["loc"]
    ]
    if extra_fields and len(extra_fields) == len(errors):
        move_only = sorted(f for f in extra_fields if f in MOVE_ONLY_FIELDS)
        server = sorted(f for f in extra_fields if f in SERVER_FIELDS)
        unknown = sorted(set(extra_fields) - set(move_only) - set(server))
        parts = []
        if move_only:
            parts.append(
                f"{', '.join(move_only)} can only change through POST /api/cards/{{id}}/move."
            )
        if server:
            parts.append(f"{', '.join(server)} are set by the server and cannot be edited.")
        if unknown:
            parts.append(f"{', '.join(unknown)} are not card fields.")
        return JSONResponse(
            status_code=422,
            content=error_body("field_not_editable", " ".join(parts), fields=sorted(extra_fields)),
        )

    details = [{"field": _field_name(e["loc"]), "problem": e["msg"]} for e in errors]
    first = details[0] if details else {"field": "request", "problem": "is invalid"}
    message = f"{first['field']}: {first['problem']}."
    if len(details) > 1:
        message += f" ({len(details) - 1} more problem{'s' if len(details) > 2 else ''})"
    return JSONResponse(
        status_code=422, content=error_body("validation_error", message, details=details)
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, **exc.extra),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return _validation_response(exc)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(status_code=exc.status_code, content=error_body(code, message))
