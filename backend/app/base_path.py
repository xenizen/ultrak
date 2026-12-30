"""Serve the board under a sub-path, such as https://www.enochmgmt.com/ultrak/.

With BASE_PATH=/ultrak, a request for /ultrak/api/board is handled as /api/board, with
root_path set so the API docs link correctly. A proxy that already strips the prefix
works too: paths without it pass through unchanged. /ultrak without the slash redirects
to /ultrak/, so the web app's relative links resolve under the sub-path.
"""

from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import get_settings


class BasePathMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        base = get_settings().base_path
        if not base or scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        # "" is what a WSGI server such as Passenger passes when it already stripped
        # the prefix from a request for /ultrak.
        if path in (base, "") and scope["type"] == "http":
            query = scope.get("query_string", b"")
            location = f"{base}/" + (f"?{query.decode('latin-1')}" if query else "")
            await send(
                {
                    "type": "http.response.start",
                    "status": 308,
                    "headers": [(b"location", location.encode()), (b"content-length", b"0")],
                }
            )
            await send({"type": "http.response.body", "body": b""})
            return
        scope = dict(scope)
        scope["root_path"] = scope.get("root_path", "") or base
        if path.startswith(base + "/"):
            scope["path"] = path[len(base) :]
            raw = scope.get("raw_path")
            if raw is not None and raw.startswith(base.encode() + b"/"):
                scope["raw_path"] = raw[len(base) :]
        await self.app(scope, receive, send)
