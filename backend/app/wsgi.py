"""Run UltraK under a WSGI server, such as Phusion Passenger on cPanel hosting.

Passenger runs WSGI apps only, and starts and stops worker processes on demand. This
module wraps the ASGI app with a2wsgi and runs it on one event loop in a background
thread. It also runs the app's startup (the lifespan), which a2wsgi does not, so the MCP
server works.

On such hosts set OVERDUE_CHECK_MINUTES=0 and run `python -m app.overdue` from cron
instead: workers are not always running. The board still checks on every load.
"""

import asyncio
import threading
from concurrent.futures import Future

from a2wsgi import ASGIMiddleware

from app.main import app

STARTUP_TIMEOUT_SECONDS = 30


def _run_lifespan(loop: asyncio.AbstractEventLoop) -> None:
    """Start the app's lifespan on `loop` and wait until startup completes."""
    started: Future[None] = Future()
    receive_queue: asyncio.Queue = asyncio.Queue()

    async def receive():
        return await receive_queue.get()

    async def send(message):
        if message["type"] == "lifespan.startup.complete":
            started.set_result(None)
        elif message["type"] == "lifespan.startup.failed":
            started.set_exception(RuntimeError(message.get("message", "startup failed")))

    async def lifespan() -> None:
        await receive_queue.put({"type": "lifespan.startup"})
        try:
            await app({"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}, receive, send)
        except BaseException as exc:  # surfaced to the importing thread
            if not started.done():
                started.set_exception(exc)
            raise

    asyncio.run_coroutine_threadsafe(lifespan(), loop)
    started.result(timeout=STARTUP_TIMEOUT_SECONDS)


def add_trailing_slash(wsgi_app):
    """Redirect /ultrak to /ultrak/.

    The web app loads its files with relative paths, so at /ultrak (no slash) the browser
    would ask for /assets/... and show a blank page. Passenger 6.3 hands /ultrak to the
    app as SCRIPT_NAME=/ultrak, PATH_INFO=/, the same as /ultrak/, so only REQUEST_URI
    tells them apart.
    """

    def wrapped(environ, start_response):
        script = environ.get("SCRIPT_NAME", "")
        uri = environ.get("REQUEST_URI", "")
        path, _, query = uri.partition("?")
        if script and path == script:
            location = f"{script}/" + (f"?{query}" if query else "")
            start_response(
                "308 Permanent Redirect", [("Location", location), ("Content-Length", "0")]
            )
            return [b""]
        return wsgi_app(environ, start_response)

    return wrapped


def make_application():
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, name="ultrak-asgi", daemon=True).start()
    _run_lifespan(loop)
    return add_trailing_slash(ASGIMiddleware(app, loop=loop))


application = make_application()
