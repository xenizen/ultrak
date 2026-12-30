"""The MCP server that lets Claude work on the board.

It is served by the API itself at /mcp (Streamable HTTP), so the deployed board needs no
second service. Every tool calls the REST API in-process with the caller's own API token,
so Claude goes through exactly the same rules as people: the move endpoint, the risk
reason check, version checks, scopes and server-stamped times. Claude cannot write a
timestamp or skip a rule, and every change it makes is recorded with source "claude".

Connect from Claude Code:

    claude mcp add --transport http ultrak https://<board>/mcp \\
        --header "Authorization: Bearer uk_..."
"""

from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import anyio
import httpx
from fastapi import FastAPI
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import bearer_token, lookup_token
from app.config import get_settings
from app.db import SessionLocal

Column = Literal["planning", "working", "reviewing", "deployed"]
LaneName = Literal["on_track", "risk"]
CardRef = Annotated[str, Field(description="The card's key, such as UK-42, or its id")]

INSTRUCTIONS = """\
UltraK is a kanban board with four columns (planning, working, reviewing, deployed) and
two lanes (on_track, risk). Refer to cards by key, such as UK-42.

Rules the server enforces, so plan for them:
- New cards start in planning, on_track. Change column and lane only with move_card.
- Moving a card from on_track into risk needs a reason.
- The first move into working starts a countdown of when_days calendar days. A card past
  its due date moves into risk by itself and cannot return to on_track until its
  when_days is raised or it is deployed.
- Every card has a version. Pass the version you last saw to update_card or move_card;
  if someone changed the card since, you get version_conflict: re-read it and retry.
- Times are stamped by the server; you never set them.
Start with board_summary to see what needs attention.
"""

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)


def build_mcp(api: FastAPI) -> MCPServer:
    mcp = MCPServer(
        name="ultrak",
        title="UltraK board",
        instructions=INSTRUCTIONS,
        version=api.version,
    )

    async def call(
        ctx: Context,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        headers = {"X-UltraK-Source": "claude", "X-UltraK-Actor": "Claude"}
        auth = (ctx.headers or {}).get("authorization")
        if auth:
            headers["Authorization"] = auth
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        transport = httpx.ASGITransport(app=api)
        async with httpx.AsyncClient(transport=transport, base_url="http://ultrak") as client:
            response = await client.request(method, path, json=json, params=params, headers=headers)
        if response.status_code >= 400:
            try:
                body = response.json()
                raise ToolError(f"{body.get('code', 'error')}: {body.get('message', '')}")
            except ValueError:
                raise ToolError(f"HTTP {response.status_code}: {response.text[:300]}") from None
        return response.json() if response.content else None

    @mcp.tool(annotations=READ)
    async def board_summary(ctx: Context) -> dict:
        """Counts per column and lane, plus the cards at risk, blocked, due within two days,
        and finished early. The best first call."""
        return await call(ctx, "GET", "/api/board/summary")

    @mcp.tool(annotations=READ)
    async def get_board(ctx: Context) -> dict:
        """The whole board: every card, grouped by column and lane, top of each cell first."""
        return await call(ctx, "GET", "/api/board")

    @mcp.tool(annotations=READ)
    async def search_cards(
        ctx: Context,
        q: Annotated[str | None, Field(description="Words in key, title, hero, why...")] = None,
        column: Column | None = None,
        lane: LaneName | None = None,
        hero: str | None = None,
        blocked: bool | None = None,
        overdue: Annotated[bool | None, Field(description="Past due, not deployed")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
    ) -> list[dict]:
        """Find cards by text and filters. All filters are optional."""
        return await call(
            ctx,
            "GET",
            "/api/cards",
            params={
                "q": q,
                "column": column,
                "lane": lane,
                "hero": hero,
                "blocked": blocked,
                "overdue": overdue,
                "limit": limit,
            },
        )

    @mcp.tool(annotations=READ)
    async def get_card(ctx: Context, card: CardRef) -> dict:
        """One card with every field, its notes, move history and risk history."""
        return await call(ctx, "GET", f"/api/cards/{card}")

    @mcp.tool(annotations=READ)
    async def list_risks(ctx: Context) -> list[dict]:
        """Cards in the Risk lane, each with the reason it is at risk."""
        summary = await call(ctx, "GET", "/api/board/summary")
        return summary["at_risk"]

    @mcp.tool(annotations=READ)
    async def recent_activity(
        ctx: Context,
        since: Annotated[
            str | None, Field(description="ISO 8601 time; only changes after it")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
    ) -> list[dict]:
        """What changed on the board, oldest first: cards created, moves, notes, risks."""
        return await call(ctx, "GET", "/api/activity", params={"since": since, "limit": limit})

    @mcp.tool(annotations=WRITE)
    async def create_card(
        ctx: Context,
        title: str,
        hero: Annotated[str, Field(description="Who owns the card")] = "",
        why: str = "",
        what: str = "",
        how: str = "",
        when_days: Annotated[int, Field(ge=1, description="Estimate in calendar days")] = 1,
        however: Annotated[str, Field(description="Caveats and risks")] = "",
        blocked: bool = False,
    ) -> dict:
        """Create a card. It starts in planning, on_track, at the bottom."""
        return await call(
            ctx,
            "POST",
            "/api/cards",
            json={
                "title": title,
                "hero": hero,
                "why": why,
                "what": what,
                "how": how,
                "when_days": when_days,
                "however": however,
                "blocked": blocked,
            },
        )

    @mcp.tool(annotations=WRITE)
    async def update_card(
        ctx: Context,
        card: CardRef,
        version: Annotated[
            int | None, Field(description="The version you last saw; refused if it changed")
        ] = None,
        title: str | None = None,
        hero: str | None = None,
        why: str | None = None,
        what: str | None = None,
        how: str | None = None,
        when_days: Annotated[int | None, Field(ge=1)] = None,
        however: str | None = None,
        blocked: bool | None = None,
    ) -> dict:
        """Edit a card's fields. Only the fields you pass change. To change column or
        lane, use move_card."""
        fields = {
            "title": title,
            "hero": hero,
            "why": why,
            "what": what,
            "how": how,
            "when_days": when_days,
            "however": however,
            "blocked": blocked,
            "version": version,
        }
        body = {k: v for k, v in fields.items() if v is not None}
        return await call(ctx, "PATCH", f"/api/cards/{card}", json=body)

    @mcp.tool(annotations=WRITE)
    async def move_card(
        ctx: Context,
        card: CardRef,
        column: Column,
        lane: LaneName = "on_track",
        reason: Annotated[
            str | None, Field(description="Required when moving from on_track into risk")
        ] = None,
        position: Annotated[
            int | None, Field(ge=0, description="0 is the top of the cell; omit for bottom")
        ] = None,
        version: int | None = None,
    ) -> dict:
        """Move a card to a column and lane. The server stamps all the times and applies
        the risk rules. early_finish in the result is true when the card was deployed a
        day or more early."""
        body = {
            "column": column,
            "lane": lane,
            "reason": reason,
            "position": position,
            "version": version,
        }
        return await call(
            ctx,
            "POST",
            f"/api/cards/{card}/move",
            json={k: v for k, v in body.items() if v is not None},
        )

    @mcp.tool(annotations=WRITE)
    async def add_comment(ctx: Context, card: CardRef, body: str) -> dict:
        """Add a note to a card. Notes are append only."""
        return await call(ctx, "POST", f"/api/cards/{card}/comments", json={"body": body})

    @mcp.tool(annotations=WRITE)
    async def set_blocked(
        ctx: Context,
        card: CardRef,
        blocked: bool,
        note: Annotated[str | None, Field(description="Optional note saying why")] = None,
    ) -> dict:
        """Mark a card blocked or unblocked, optionally with a note saying why."""
        result = await call(ctx, "PATCH", f"/api/cards/{card}", json={"blocked": blocked})
        if note:
            await call(ctx, "POST", f"/api/cards/{card}/comments", json={"body": note})
        return result

    @mcp.tool(annotations=DESTRUCTIVE)
    async def delete_card(ctx: Context, card: CardRef, version: int | None = None) -> str:
        """Delete a card with its notes and history. Needs a token with the delete scope.
        Ask the person first."""
        params = {"version": version} if version is not None else None
        await call(ctx, "DELETE", f"/api/cards/{card}", params=params)
        return f"Deleted {card}."

    return mcp


class McpGate:
    """Serves /mcp: checks the API token, then hands the request to the MCP server.

    With AUTH=on a request needs `Authorization: Bearer uk_...` with a live token; anything
    else gets 401, which is what MCP clients expect. The tools pass the same token on to
    the REST API, which checks its scopes.
    """

    def __init__(self, mcp: MCPServer) -> None:
        self.mcp = mcp
        self.app: ASGIApp | None = None

    @asynccontextmanager
    async def running(self):
        # A session manager runs only once, so each app start builds a fresh one.
        self.app = self.mcp.streamable_http_app(
            streamable_http_path="/mcp",
            stateless_http=True,
            json_response=True,
            # The token check below protects the endpoint; the host check is for servers
            # that bind to localhost without auth.
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        async with self.mcp.session_manager.run():
            yield
        self.app = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if get_settings().auth_on and not await anyio.to_thread.run_sync(_token_ok, scope):
            await _send_401(send)
            return
        if self.app is None:
            raise RuntimeError("The MCP server is not running; start the app's lifespan.")
        await self.app(scope, receive, send)


def _token_ok(scope: Scope) -> bool:
    headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
    token = bearer_token(headers)
    if token is None:
        return False
    session: Session
    with SessionLocal() as session:
        return lookup_token(session, token) is not None


async def _send_401(send: Send) -> None:
    body = (
        b'{"code":"not_authenticated","message":"Send an UltraK API token as '
        b"'Authorization: Bearer uk_...'. Create one in the board's API tokens panel.\"}"
    )
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"www-authenticate", b"Bearer"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
