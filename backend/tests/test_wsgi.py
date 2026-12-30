"""The WSGI entry point that Passenger uses on cPanel hosting."""

import io
import json
from wsgiref.util import setup_testing_defaults


def call(
    application, method: str, path: str, body: dict | None = None, **extra: str
) -> tuple[str, bytes]:
    data = json.dumps(body).encode() if body is not None else b""
    environ: dict = {
        **extra,
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(data)),
        "CONTENT_TYPE": "application/json",
        "HTTP_ACCEPT": "application/json, text/event-stream",
        "wsgi.input": io.BytesIO(data),
    }
    setup_testing_defaults(environ)
    status: list[str] = []
    body = b"".join(application(environ, lambda s, _headers, _exc=None: status.append(s)))
    return status[0], body


def test_wsgi_serves_the_api_and_mcp() -> None:
    from app.wsgi import application

    status, body = call(application, "GET", "/api/health")
    assert status.startswith("200")
    assert json.loads(body)["status"] == "ok"

    # The MCP server needs the app's startup, which the WSGI wrapper runs.
    status, body = call(
        application,
        "POST",
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        },
    )
    assert status.startswith("200"), body
    assert json.loads(body)["result"]["serverInfo"]["name"] == "ultrak"


def test_overdue_command_runs(capsys) -> None:
    from app import overdue

    overdue.main()
    assert "overdue card(s) into Risk" in capsys.readouterr().out


def test_sub_path_without_slash_redirects_under_passenger() -> None:
    from app.wsgi import application

    # Passenger 6.3 passes /ultrak and /ultrak/ the same way; REQUEST_URI differs.
    status, _ = call(
        application, "GET", "/", SCRIPT_NAME="/ultrak", REQUEST_URI="/ultrak", QUERY_STRING=""
    )
    assert status.startswith("308")
    status, _ = call(
        application,
        "GET",
        "/api/health",
        SCRIPT_NAME="/ultrak",
        REQUEST_URI="/ultrak/api/health",
    )
    assert status.startswith("200")
