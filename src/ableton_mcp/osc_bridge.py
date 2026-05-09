"""UDP/OSC bridge to AbletonOSC (running inside Live).

Outbound: 127.0.0.1:11000 (AbletonOSC request port — fixed).
Inbound:  127.0.0.1:11001 (AbletonOSC reply port — fixed).

These ports are AbletonOSC constants; the daemon does NOT make them
configurable. If the user has a UDP collision, swap a different OSC tool.

ADC-IMPLEMENTS: adc-022-impl-06
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

# python-osc is the de-facto Python OSC library; AbletonOSC's own README
# recommends it. Lazy import so unit tests in mock-mode don't require it.

logger = logging.getLogger(__name__)


class OscError(Exception):
    """Base class for OSC bridge errors. Maps to JSON-RPC error envelopes."""


class LiveNotReachable(OscError):
    """Live not running or AbletonOSC remote script not enabled — JSON-RPC -32001."""


class UnknownOscAddress(OscError):
    """AbletonOSC echoed `/live/error` with 'Unknown address' — JSON-RPC -32002."""


class ArgumentMismatch(OscError):
    """AbletonOSC echoed `/live/error` with 'Wrong number of arguments' — JSON-RPC -32003."""


class OscReplyTimeout(OscError):
    """No reply received in the timeout window — JSON-RPC -32004."""


class OscBridge:
    """Synchronous request/reply over UDP/OSC. One in-flight request at a time.

    The class is intentionally simple: one outbound socket, one inbound
    listener thread, an `Event`-gated single-slot for the most recent reply.
    AbletonOSC echoes the request address back as the reply address, so we
    correlate by-address rather than by-id.
    """

    REQ_HOST = "127.0.0.1"
    REQ_PORT = 11000
    REPLY_HOST = "127.0.0.1"
    REPLY_PORT = 11001

    def __init__(self, request_timeout_s: float = 2.0) -> None:
        self._timeout = request_timeout_s
        self._lock = threading.Lock()
        self._pending_address: str | None = None
        self._reply_event = threading.Event()
        self._reply_args: tuple[Any, ...] | None = None
        self._reply_address: str | None = None
        self._client = None  # type: ignore[assignment]
        self._server = None  # type: ignore[assignment]
        self._server_thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        """Bind sockets and start the listener thread. Idempotent."""
        if self._started:
            return
        from pythonosc.dispatcher import Dispatcher  # noqa: PLC0415
        from pythonosc.osc_server import ThreadingOSCUDPServer  # noqa: PLC0415
        from pythonosc.udp_client import SimpleUDPClient  # noqa: PLC0415

        self._client = SimpleUDPClient(self.REQ_HOST, self.REQ_PORT)
        dispatcher = Dispatcher()
        # Catch every reply address — we route by `_pending_address`.
        dispatcher.set_default_handler(self._on_reply)
        self._server = ThreadingOSCUDPServer((self.REPLY_HOST, self.REPLY_PORT), dispatcher)
        self._server_thread = threading.Thread(
            target=self._server.serve_forever, daemon=True, name="osc-bridge-listener"
        )
        self._server_thread.start()
        self._started = True
        logger.info(
            "OscBridge listening on %s:%d → AbletonOSC at %s:%d",
            self.REPLY_HOST,
            self.REPLY_PORT,
            self.REQ_HOST,
            self.REQ_PORT,
        )

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._server_thread is not None:
            self._server_thread.join(timeout=1.0)
        self._started = False

    def ping(self) -> bool:
        """Probe AbletonOSC via /live/test. Returns True on reply within timeout."""
        try:
            args = self.send("/live/test", [])
            # AbletonOSC replies with `/live/test ok` on success.
            return any(str(a).lower() == "ok" for a in args)
        except OscError:
            return False

    def _on_reply(self, address: str, *args: Any) -> None:
        # Capture every inbound message — we filter inside `send()`.
        if self._pending_address is None:
            return
        # AbletonOSC echoes the same address as the request. /live/error is
        # used for protocol errors (unknown address, wrong args).
        if address == self._pending_address or address == "/live/error":
            self._reply_address = address
            self._reply_args = tuple(args)
            self._reply_event.set()

    def send(self, address: str, args: list[Any]) -> tuple[Any, ...]:
        """Send an OSC message, await the matched reply, return reply args.

        Raises:
            LiveNotReachable: client socket failed to send.
            UnknownOscAddress / ArgumentMismatch: AbletonOSC replied on /live/error.
            OscReplyTimeout: no reply in `request_timeout_s`.
        """
        if not self._started:
            raise LiveNotReachable("OscBridge not started")
        with self._lock:
            self._pending_address = address
            self._reply_event.clear()
            self._reply_args = None
            self._reply_address = None
            try:
                assert self._client is not None
                self._client.send_message(address, args)
            except OSError as e:
                raise LiveNotReachable(str(e)) from e
            got = self._reply_event.wait(self._timeout)
            address_seen = self._reply_address
            args_seen = self._reply_args
            self._pending_address = None
            if not got or args_seen is None:
                raise OscReplyTimeout(f"no reply for {address} within {self._timeout}s")
            if address_seen == "/live/error":
                msg = " ".join(str(a) for a in args_seen)
                lower = msg.lower()
                if "unknown" in lower:
                    raise UnknownOscAddress(msg)
                if "argument" in lower:
                    raise ArgumentMismatch(msg)
                # Fall through to a generic OscError.
                raise OscError(msg)
            return args_seen

    def send_oneway(self, address: str, args: list[Any]) -> None:
        """Send an OSC message without awaiting a reply.

        AbletonOSC's setter / action endpoints (e.g. ``/live/song/set/tempo``,
        ``/live/song/start_playing``) do not emit an acknowledgment — they
        apply the change and stay silent. Calling :meth:`send` on those
        addresses always times out even when the side-effect lands. Use this
        method for tools whose ``output_keys`` is empty.
        """
        if not self._started:
            raise LiveNotReachable("OscBridge not started")
        try:
            assert self._client is not None
            self._client.send_message(address, args)
        except OSError as e:
            raise LiveNotReachable(str(e)) from e
