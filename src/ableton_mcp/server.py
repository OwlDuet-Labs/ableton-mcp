"""Streamable-HTTP MCP server for the ableton-mcp companion daemon.

ADC-IMPLEMENTS: adc-022-impl-06

Implements a minimal MCP-over-HTTP server using Starlette + uvicorn. We
deliberately do NOT use FastMCP / the full mcp SDK transport because (a)
this daemon's surface is tiny and curated, (b) we want full control over
JSON-RPC error codes -32001..-32004 per the contract, and (c) the wire
format the Flutter client speaks is plain JSON-RPC 2.0 over POST, not
Server-Sent Events.

Endpoints:
    POST /mcp          - JSON-RPC 2.0 envelope. Methods: initialize,
                         tools/list, tools/call.
    GET  /healthz      - 200 OK with {"status": "ok"}.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .osc_bridge import (
    ArgumentMismatch,
    LiveNotReachable,
    OscBridge,
    OscError,
    OscReplyTimeout,
    UnknownOscAddress,
)
from .tools import TOOLS, tool_by_name, tools_list_response

logger = logging.getLogger(__name__)


# JSON-RPC error codes (mirrored in AbletonMcpHttpClient on the Dart side).
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603

ERR_LIVE_NOT_REACHABLE = -32001
ERR_UNKNOWN_OSC_ADDRESS = -32002
ERR_ARGUMENT_MISMATCH = -32003
ERR_OSC_REPLY_TIMEOUT = -32004


def _jsonrpc_ok(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _wrap_tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    """Wrap a tool's payload in MCP standard tools/call result envelope.

    MCP clients (incl. OwluA's McpUtils.extractResult) expect:
        result.structuredContent: <typed payload>
        result.content[0].(type=text, text=<json-encoded payload>)
        result.isError: bool

    Without this wrapping the client treats the response as schema-less and
    falls back to a stub (which is what was making song_get_num_tracks read
    as 0 from inside Lua).
    """
    return {
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "structuredContent": payload,
        "isError": False,
    }


def _jsonrpc_err(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


class AbletonMcpServer:
    """The HTTP/MCP server. Holds the OSC bridge (or mock state)."""

    def __init__(self, *, mock: bool = False) -> None:
        self.mock = mock
        self._bridge: OscBridge | None = None
        if not mock:
            self._bridge = OscBridge()

    def start(self) -> None:
        if self._bridge is not None:
            self._bridge.start()

    def stop(self) -> None:
        if self._bridge is not None:
            self._bridge.stop()

    # ── MCP method dispatch ────────────────────────────────────────────

    async def handle_jsonrpc(self, body: dict[str, Any]) -> dict[str, Any]:
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}

        if method == "initialize":
            return _jsonrpc_ok(
                req_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ableton-mcp", "version": "0.1.0"},
                },
            )
        if method == "tools/list":
            return _jsonrpc_ok(req_id, {"tools": tools_list_response()})
        if method == "tools/call":
            return await self._handle_tools_call(req_id, params)
        return _jsonrpc_err(req_id, ERR_METHOD_NOT_FOUND, f"unknown method '{method}'")

    async def _handle_tools_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str):
            return _jsonrpc_err(req_id, ERR_INVALID_PARAMS, "params.name (string) required")
        tool = tool_by_name(name)
        if tool is None:
            return _jsonrpc_err(
                req_id, ERR_METHOD_NOT_FOUND, f"unknown tool '{name}'"
            )

        if self.mock:
            return _jsonrpc_ok(req_id, _wrap_tool_result(_mock_reply(tool, args)))

        # Real OSC path.
        if self._bridge is None:
            return _jsonrpc_err(
                req_id, ERR_LIVE_NOT_REACHABLE, "OSC bridge not started"
            )
        try:
            osc_args = _osc_args_from_inputs(tool, args)
            # Tools with no output_keys (setters, actions like start_playing)
            # don't get an OSC reply from AbletonOSC — fire-and-forget.
            # Otherwise the request would always time out at request_timeout_s
            # even though the side-effect lands successfully.
            if not tool.get("output_keys"):
                self._bridge.send_oneway(tool["osc_address"], osc_args)
                return _jsonrpc_ok(req_id, _wrap_tool_result({"status": "ok"}))
            reply_args = self._bridge.send(tool["osc_address"], osc_args)
            return _jsonrpc_ok(req_id, _wrap_tool_result(_decode_reply(tool, reply_args)))
        except LiveNotReachable as e:
            return _jsonrpc_err(req_id, ERR_LIVE_NOT_REACHABLE, str(e))
        except UnknownOscAddress as e:
            return _jsonrpc_err(req_id, ERR_UNKNOWN_OSC_ADDRESS, str(e))
        except ArgumentMismatch as e:
            return _jsonrpc_err(req_id, ERR_ARGUMENT_MISMATCH, str(e))
        except OscReplyTimeout as e:
            return _jsonrpc_err(req_id, ERR_OSC_REPLY_TIMEOUT, str(e))
        except OscError as e:
            return _jsonrpc_err(req_id, ERR_INTERNAL, str(e))


def _osc_args_from_inputs(tool: dict[str, Any], args: dict[str, Any]) -> list[Any]:
    """Encode MCP-named args as positional OSC args in JSON Schema property order."""
    schema = tool.get("inputSchema", {})
    props = schema.get("properties", {})
    return [args[k] for k in props if k in args]


def _decode_reply(tool: dict[str, Any], reply_args: tuple[Any, ...]) -> dict[str, Any]:
    """Decode an OSC reply-args tuple into a structured JSON-RPC `result`."""
    keys = tool.get("output_keys", [])
    out: dict[str, Any] = {"status": "ok"}
    for i, k in enumerate(keys):
        if i < len(reply_args):
            v = reply_args[i]
            # `clip_slot_get_clip` returns 1/0 for has_clip — invert.
            if tool["name"] == "clip_slot_get_clip" and k == "is_empty":
                out[k] = bool(v) is False
            else:
                out[k] = v
    return out


def _mock_reply(tool: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """Deterministic mock replies that satisfy the seed-plan tests."""
    name = tool["name"]
    if name == "song_get_tempo":
        return {"status": "ok", "bpm": 120.0}
    if name == "song_set_tempo":
        return {"status": "ok"}
    if name == "track_get_armed_tracks":
        return {"status": "ok", "indices": [0, 1, 2]}
    if name == "clip_slot_get_clip":
        # Default: empty (test fixtures override per-call when needed).
        return {"status": "ok", "is_empty": True}
    if name == "clip_slot_fire":
        return {"status": "ok"}
    if name == "track_set_arm":
        return {"status": "ok"}
    if name == "browser_load_instrument":
        return {"status": "ok", "loaded": True}
    if name == "browser_load_audio_effect":
        return {"status": "ok", "loaded": True}
    if name == "browser_load_to_slot":
        return {"status": "ok", "loaded": True}
    if name == "song_get_num_tracks":
        return {"status": "ok", "num_tracks": 8}
    return {"status": "ok"}


# ── ASGI app ──────────────────────────────────────────────────────────


def build_app(*, mock: bool) -> Starlette:
    server = AbletonMcpServer(mock=mock)

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "mock": mock})

    async def mcp_endpoint(request: Request) -> JSONResponse:
        try:
            raw = await request.body()
            body = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            return JSONResponse(
                _jsonrpc_err(None, ERR_PARSE, f"parse error: {e}"), status_code=400
            )
        if not isinstance(body, dict):
            return JSONResponse(
                _jsonrpc_err(None, ERR_INVALID_REQUEST, "envelope must be an object"),
                status_code=400,
            )
        result = await server.handle_jsonrpc(body)
        # JSON-RPC always returns 200; protocol errors live inside `error`.
        return JSONResponse(result)

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        server.start()
        try:
            yield
        finally:
            server.stop()

    app = Starlette(
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Route("/mcp", mcp_endpoint, methods=["POST"]),
        ],
        lifespan=lifespan,
    )
    app.state.server = server
    return app
