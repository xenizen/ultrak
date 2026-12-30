"""Who is making a request.

Until users arrive (Phase 5), clients say who they are with two optional headers. The web
app sends source "web" and the name its user typed; an agent such as Claude sends source
"claude". Requests without headers count as source "api".

A request made with an API token always records the token's source, whatever the header
says, and the token's name when no X-UltraK-Actor is sent. So Claude's changes show as
Claude's even if a client forgets the headers.

    X-UltraK-Source: web | api | claude
    X-UltraK-Actor:  a display name, such as "Enoch" or "Claude"

"system" is reserved for the server itself (for example the overdue job in Phase 3).
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from app.auth import PrincipalDep
from app.errors import ApiError
from app.models import ChangeSource

MAX_ACTOR_LENGTH = 100
CLIENT_SOURCES = [s.value for s in ChangeSource if s is not ChangeSource.system]


@dataclass(frozen=True)
class Actor:
    source: ChangeSource
    name: str


def get_actor(
    principal: PrincipalDep,
    x_ultrak_source: Annotated[
        str | None, Header(description=f"One of {', '.join(CLIENT_SOURCES)}. Default api.")
    ] = None,
    x_ultrak_actor: Annotated[
        str | None, Header(description="Display name of the person or agent acting.")
    ] = None,
) -> Actor:
    source_text = (x_ultrak_source or ChangeSource.api.value).strip().lower()
    if source_text not in CLIENT_SOURCES:
        raise ApiError(
            422,
            "invalid_source",
            f"X-UltraK-Source must be one of {', '.join(CLIENT_SOURCES)}.",
        )
    name = (x_ultrak_actor or "").strip()
    if len(name) > MAX_ACTOR_LENGTH:
        raise ApiError(
            422,
            "invalid_actor",
            f"X-UltraK-Actor must be at most {MAX_ACTOR_LENGTH} characters.",
        )
    if principal.token_source is not None:
        return Actor(source=principal.token_source, name=name or principal.token_name)
    return Actor(source=ChangeSource(source_text), name=name)


ActorDep = Annotated[Actor, Depends(get_actor)]
