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


def make_application() -> ASGIMiddleware:
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, name="ultrak-asgi", daemon=True).start()
    _run_lifespan(loop)
    return ASGIMiddleware(app, loop=loop)


application = make_application()
