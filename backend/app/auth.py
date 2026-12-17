"""Who may use the board, and with what rights.

Two ways in, until users and accounts arrive in Phase 5:

Web app
    People sign in with the board's shared password (BOARD_PASSWORD) and get a signed
    session cookie. A session can do everything, including managing API tokens.

API tokens
    Scripts and agents such as Claude send `Authorization: Bearer uk_...`. A token has
    scopes (read, write, delete), an optional expiry, and can be revoked. Only a hash is
    stored. Changes made with a token record the token's source (api or claude) and name,
    so the board shows that Claude made them, whatever headers the client sends.

Every /api route except health and sign-in needs one of these, with the scope the HTTP
method calls for: GET needs read, DELETE needs delete, anything else needs write. With
AUTH=off (local development and tests) everyone is let in with every scope.

A browser session's writes must also carry the X-UltraK-Source header, which the web app
always sends. Another site cannot add that header to a request without the browser asking
the API first (CORS), so a forged form post from elsewhere is refused.
"""

import hashlib
import hmac
import secrets
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import ApiToken, ChangeSource, TokenScope

TOKEN_PREFIX = "uk_"
SESSION_COOKIE = "ultrak_session"
ALL_SCOPES = frozenset(TokenScope)
# Writes to last_used_at at most this often per token, to spare the database.
LAST_USED_RESOLUTION = timedelta(minutes=1)
# Sign-in attempts: this many failures from one address in the window locks it out.
MAX_FAILED_SIGN_INS = 10
FAILED_SIGN_IN_WINDOW_SECONDS = 15 * 60

SessionDep = Annotated[Session, Depends(get_session)]

_generated_secret = secrets.token_urlsafe(32)


@dataclass(frozen=True)
class Principal:
    """The caller of one request."""

    kind: Literal["open", "session", "token"]
    scopes: frozenset[TokenScope] = field(default=ALL_SCOPES)
    token_id: uuid.UUID | None = None
    token_name: str = ""
    token_source: ChangeSource | None = None

    @property
    def can_manage_tokens(self) -> bool:
        return self.kind in ("open", "session")


# ---------- tokens ----------


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def create_token(
    session: Session,
    *,
    name: str,
    scopes: list[TokenScope],
    source: ChangeSource,
    expires_in_days: int | None,
) -> tuple[ApiToken, str]:
    """Create a token. Returns the row and the token text, which is never shown again."""
    token = new_token()
    row = ApiToken(
        name=name,
        prefix=token[: len(TOKEN_PREFIX) + 4],
        token_hash=hash_token(token),
        scopes=sorted({s.value for s in scopes}),
        source=source,
        created_at=clock.now(),
        expires_at=(clock.now() + timedelta(days=expires_in_days)) if expires_in_days else None,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row, token


def lookup_token(session: Session, token: str) -> ApiToken | None:
    """The live token with this text, or None if it is unknown, revoked or expired."""
    if not token.startswith(TOKEN_PREFIX):
        return None
    row = session.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token)))
    now = clock.now()
    if row is None or row.revoked_at is not None:
        return None
    if row.expires_at is not None and row.expires_at <= now:
        return None
    if row.last_used_at is None or now - row.last_used_at >= LAST_USED_RESOLUTION:
        row.last_used_at = now
        session.commit()
    return row


def token_principal(row: ApiToken) -> Principal:
    return Principal(
        kind="token",
        scopes=frozenset(TokenScope(s) for s in row.scopes),
        token_id=row.id,
        token_name=row.name,
        token_source=row.source,
    )


def bearer_token(request_headers) -> str | None:
    header = request_headers.get("authorization") or ""
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


# ---------- browser sessions ----------


def _secret() -> bytes:
    return (get_settings().secret_key or _generated_secret).encode()


def _session_signature(expires: int) -> str:
    # The password is part of what is signed, so changing it signs every browser out.
    password_fingerprint = hashlib.sha256(get_settings().board_password.encode()).hexdigest()
    message = f"session:{expires}:{password_fingerprint}".encode()
    return hmac.new(_secret(), message, hashlib.sha256).hexdigest()


def make_session_cookie(now: float | None = None) -> tuple[str, int]:
    expires = int((now or time.time()) + get_settings().session_days * 86400)
    return f"{expires}.{_session_signature(expires)}", expires


def session_cookie_valid(value: str | None, now: float | None = None) -> bool:
    if not value or not get_settings().board_password:
        return False
    expires_text, _, signature = value.partition(".")
    if not expires_text.isdigit():
        return False
    expires = int(expires_text)
    if expires <= (now or time.time()):
        return False
    return hmac.compare_digest(signature, _session_signature(expires))


# ---------- dependencies ----------


def unauthorized(message: str = "Sign in, or send an API token as 'Authorization: Bearer ...'."):
    return ApiError(
        401,
        "not_authenticated",
        message,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_principal(request: Request, session: SessionDep) -> Principal:
    """Who is calling. Raises 401 when auth is on and there is no valid credential."""
    if not get_settings().auth_on:
        return Principal(kind="open")
    token = bearer_token(request.headers)
    if token is not None:
        row = lookup_token(session, token)
        if row is None:
            raise unauthorized("This API token is unknown, revoked or expired.")
        return token_principal(row)
    if session_cookie_valid(request.cookies.get(SESSION_COOKIE)):
        if request.method not in ("GET", "HEAD", "OPTIONS") and not request.headers.get(
            "x-ultrak-source"
        ):
            raise ApiError(
                403,
                "missing_source_header",
                "Writes from a browser session must send the X-UltraK-Source header.",
            )
        return Principal(kind="session")
    raise unauthorized()


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def scope_for_method(method: str) -> TokenScope:
    if method in ("GET", "HEAD", "OPTIONS"):
        return TokenScope.read
    if method == "DELETE":
        return TokenScope.delete
    return TokenScope.write


def require_access(request: Request, principal: PrincipalDep) -> Principal:
    """Router dependency: the caller needs the scope this HTTP method calls for."""
    needed = scope_for_method(request.method)
    if needed not in principal.scopes:
        raise ApiError(
            403,
            "insufficient_scope",
            f"This token does not have the {needed.value} scope.",
            needed_scope=needed.value,
        )
    return principal


def require_token_admin(principal: PrincipalDep) -> Principal:
    if not principal.can_manage_tokens:
        raise ApiError(
            403,
            "insufficient_scope",
            "API tokens can only be managed from the signed-in web app.",
        )
    return principal


# ---------- sign-in attempts ----------

_failures: dict[str, deque[float]] = defaultdict(deque)


def _client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _recent_failures(address: str, now: float) -> deque[float]:
    window = _failures[address]
    while window and window[0] <= now - FAILED_SIGN_IN_WINDOW_SECONDS:
        window.popleft()
    return window


def reset_sign_in_failures() -> None:
    _failures.clear()


# ---------- schemas ----------


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Annotated[str, StringConstraints(max_length=500)]


class AuthStatus(BaseModel):
    auth: Literal["on", "off"]
    signed_in: bool
    via: Literal["open", "session", "token"] | None
    scopes: list[TokenScope]
    can_manage_tokens: bool
    password_set: bool


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    scopes: Annotated[
        list[TokenScope],
        Field(min_length=1, description="read, write and/or delete"),
    ] = [TokenScope.read, TokenScope.write]
    source: Annotated[
        Literal[ChangeSource.claude, ChangeSource.api],
        Field(description="Recorded on every change made with the token"),
    ] = ChangeSource.claude
    expires_in_days: Annotated[
        int | None, Field(ge=1, le=3650, description="Omit for a token that never expires")
    ] = 90


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[TokenScope]
    source: ChangeSource
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class TokenCreated(TokenOut):
    token: str = Field(description="The token itself. It is shown only this once.")


# ---------- endpoints ----------

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/status")
def auth_status(request: Request, session: SessionDep) -> AuthStatus:
    """Whether auth is on, and whether this request is signed in."""
    settings = get_settings()
    try:
        principal: Principal | None = get_principal(request, session)
    except ApiError:
        principal = None
    return AuthStatus(
        auth=settings.auth,
        signed_in=principal is not None,
        via=principal.kind if principal else None,
        scopes=sorted(principal.scopes) if principal else [],
        can_manage_tokens=bool(principal and principal.can_manage_tokens),
        password_set=bool(settings.board_password),
    )


@router.post("/sign-in", status_code=status.HTTP_204_NO_CONTENT)
def sign_in(payload: SignIn, request: Request, response: Response) -> Response:
    """Sign in to the web app with the board password. Sets a session cookie."""
    settings = get_settings()
    if not settings.board_password:
        raise ApiError(403, "sign_in_disabled", "No board password is set, so web sign-in is off.")
    now = time.time()
    address = _client_address(request)
    failures = _recent_failures(address, now)
    if len(failures) >= MAX_FAILED_SIGN_INS:
        raise ApiError(
            429, "too_many_attempts", "Too many wrong passwords. Try again in 15 minutes."
        )
    if not hmac.compare_digest(payload.password.encode(), settings.board_password.encode()):
        failures.append(now)
        raise ApiError(401, "wrong_password", "That password is not right.")
    failures.clear()
    value, expires = make_session_cookie(now)
    response.status_code = status.HTTP_204_NO_CONTENT
    response.set_cookie(
        SESSION_COOKIE,
        value,
        max_age=expires - int(now),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path=settings.base_path or "/",
    )
    return response


@router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(response: Response) -> Response:
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(SESSION_COOKIE, path=get_settings().base_path or "/")
    return response


tokens_router = APIRouter(
    prefix="/api/tokens",
    tags=["tokens"],
    dependencies=[Depends(require_token_admin)],
)


@tokens_router.get("")
def list_tokens(session: SessionDep) -> list[TokenOut]:
    """Every token, newest first. Token texts are never shown again after creation."""
    rows = session.scalars(select(ApiToken).order_by(ApiToken.created_at.desc())).all()
    return [TokenOut.model_validate(r) for r in rows]


@tokens_router.post("", status_code=status.HTTP_201_CREATED)
def create_token_endpoint(payload: TokenCreate, session: SessionDep) -> TokenCreated:
    """Create a token. Copy it from the response: it is shown only once."""
    row, token = create_token(
        session,
        name=payload.name,
        scopes=payload.scopes,
        source=payload.source,
        expires_in_days=payload.expires_in_days,
    )
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=token)


@tokens_router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: uuid.UUID, session: SessionDep) -> Response:
    """Revoke a token. It stops working at once; the row stays for the record."""
    row = session.get(ApiToken, token_id)
    if row is None:
        raise ApiError(404, "token_not_found", f"No token with id {token_id}.")
    if row.revoked_at is None:
        row.revoked_at = clock.now()
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
