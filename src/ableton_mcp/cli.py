"""CLI entry point for the ableton-mcp companion daemon.

ADC-IMPLEMENTS: adc-022-impl-06
"""

from __future__ import annotations

import json
import logging
import sys

import click
import uvicorn

from .server import build_app
from .tools import tools_list_response


@click.group()
def cli() -> None:
    """ableton-mcp: HTTP/MCP companion daemon for AbletonOSC."""


@cli.command("serve")
@click.option("--port", default=11080, type=int, show_default=True, help="HTTP port")
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Bind host (loopback by default — never expose to network).",
)
@click.option(
    "--mock",
    is_flag=True,
    default=False,
    help="Mock mode: do not bind UDP/OSC sockets; return canned tool replies.",
)
@click.option("--log-level", default="info", show_default=True)
def serve(port: int, host: str, mock: bool, log_level: str) -> None:
    """Run the HTTP/MCP server."""
    logging.basicConfig(level=getattr(logging, log_level.upper(), logging.INFO))
    app = build_app(mock=mock)
    uvicorn.run(app, host=host, port=port, log_level=log_level)


@cli.command("dump-tools")
def dump_tools() -> None:
    """Print tools/list response as JSON and exit. Used by the binding generator."""
    json.dump({"tools": tools_list_response()}, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    cli()
