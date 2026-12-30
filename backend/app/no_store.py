"""Tell caches never to store API or MCP responses.

Shared hosts often put a caching proxy in front of apps (InMotion's nginx does). Without
this header it served one cached /api/auth/status to everyone, so signing in seemed to
do nothing, and it could hand one person's board to another. The web app's own files are
left cacheable.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

NO_STORE = (b"cache-control", b"no-store, private")


class NoStoreMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not (path.startswith("/api") or path.startswith("/mcp")):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    h for h in message.get("headers", []) if h[0].lower() != b"cache-control"
                ]
                headers.append(NO_STORE)
                headers.append((b"vary", b"Cookie, Authorization"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_no_store)
