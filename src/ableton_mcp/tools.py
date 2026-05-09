"""Curated tool catalogue for the ableton-mcp daemon.

Each entry maps an MCP tool name (used over JSON-RPC) to:
  - osc_address:     the AbletonOSC OSC address it forwards to
  - input_schema:    JSON Schema for the tool's arguments
  - output_keys:     names of the reply fields when AbletonOSC echoes a value

The naming convention is ``<module>_<verb>_<rest>``, mirroring the
AbletonOSC URL structure (`/live/<module>/<verb>/<rest>` → `<module>_<verb>_<rest>`).
This keeps the Teal binding flat and parallel to ``protools_mcp.tl`` /
``reaper_mcp.tl``.

ADC-IMPLEMENTS: adc-022-impl-06, adc-022-impl-11

Listener subscriptions (``*_start_listen`` / ``*_stop_listen``) are
intentionally NOT exposed in v1 — see ``<adc-022-impl-12>``.
"""

from __future__ import annotations

from typing import Any

# Each tool definition. We keep the catalogue narrow but cover (a) the seed
# plans' tools and (b) PR #194 browser endpoints, the load-bearing motivation
# for the AbletonOSC swap.
TOOLS: list[dict[str, Any]] = [
    # ── song / transport ────────────────────────────────────────────────
    {
        "name": "song_get_tempo",
        "description": "Get the current Live song tempo (BPM).",
        "osc_address": "/live/song/get/tempo",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": ["bpm"],
    },
    {
        "name": "song_set_tempo",
        "description": "Set the Live song tempo (BPM).",
        "osc_address": "/live/song/set/tempo",
        "inputSchema": {
            "type": "object",
            "properties": {"bpm": {"type": "number", "minimum": 20, "maximum": 999}},
            "required": ["bpm"],
        },
        "output_keys": [],
    },
    {
        "name": "song_start_playing",
        "description": "Start Live transport playback from the current position.",
        "osc_address": "/live/song/start_playing",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": [],
    },
    {
        "name": "song_stop_playing",
        "description": "Stop Live transport playback.",
        "osc_address": "/live/song/stop_playing",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": [],
    },
    {
        "name": "song_create_audio_track",
        "description": "Append a new audio track at the end of the track list.",
        "osc_address": "/live/song/create_audio_track",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": [],
    },
    {
        "name": "song_create_midi_track",
        "description": "Append a new MIDI track at the end of the track list.",
        "osc_address": "/live/song/create_midi_track",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": [],
    },
    {
        "name": "song_get_num_tracks",
        "description": "Return the current total number of tracks in the song.",
        "osc_address": "/live/song/get/num_tracks",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": ["num_tracks"],
    },
    {
        "name": "song_delete_track",
        "description": "Delete the track at the given index.",
        "osc_address": "/live/song/delete_track",
        "inputSchema": {
            "type": "object",
            "properties": {"track_index": {"type": "integer", "minimum": 0}},
            "required": ["track_index"],
        },
        "output_keys": [],
    },
    # ── tracks ──────────────────────────────────────────────────────────
    {
        "name": "track_get_armed_tracks",
        "description": "Return the indices of all currently record-armed tracks.",
        "osc_address": "/live/song/get/track/armed_tracks",
        "inputSchema": {"type": "object", "properties": {}},
        "output_keys": ["indices"],
    },
    {
        "name": "track_get_name",
        "description": "Return the display name of the track at the given index.",
        "osc_address": "/live/track/get/name",
        "inputSchema": {
            "type": "object",
            "properties": {"track_index": {"type": "integer", "minimum": 0}},
            "required": ["track_index"],
        },
        "output_keys": ["name"],
    },
    {
        "name": "track_set_arm",
        "description": "Arm or disarm the track at the given index.",
        "osc_address": "/live/track/set/arm",
        "inputSchema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer", "minimum": 0},
                "arm": {"type": "boolean"},
            },
            "required": ["track_index", "arm"],
        },
        "output_keys": [],
    },
    {
        "name": "track_set_name",
        "description": "Set the display name of the track at the given index.",
        "osc_address": "/live/track/set/name",
        "inputSchema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer", "minimum": 0},
                "name": {"type": "string", "minLength": 1},
            },
            "required": ["track_index", "name"],
        },
        "output_keys": [],
    },
    # ── clip slots ──────────────────────────────────────────────────────
    {
        "name": "clip_slot_fire",
        "description": "Fire (start) the clip slot at (track_index, scene_index).",
        "osc_address": "/live/clip_slot/fire",
        "inputSchema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer", "minimum": 0},
                "scene_index": {"type": "integer", "minimum": 0},
            },
            "required": ["track_index", "scene_index"],
        },
        "output_keys": [],
    },
    {
        "name": "clip_slot_get_clip",
        "description": "Return information about the clip in the given slot, including emptiness.",
        "osc_address": "/live/clip_slot/get/has_clip",
        "inputSchema": {
            "type": "object",
            "properties": {
                "track_index": {"type": "integer", "minimum": 0},
                "scene_index": {"type": "integer", "minimum": 0},
            },
            "required": ["track_index", "scene_index"],
        },
        # AbletonOSC's /live/clip_slot/get/has_clip returns 1/0; the daemon
        # remaps to {"is_empty": bool} for plan ergonomics.
        "output_keys": ["is_empty"],
    },
    # ── browser (PR #194 — load-bearing motivation for the swap) ────────
    {
        "name": "browser_load_instrument",
        "description": "Load an instrument from the Live browser onto the given track.",
        "osc_address": "/live/browser/load_instrument",
        "inputSchema": {
            "type": "object",
            # NB: AbletonOSC PR #194 expects positional args in (name, track_index)
            # order — see vendor/AbletonOSC/abletonosc/browser.py:225. The
            # schema's property order MUST match because _osc_args_from_inputs
            # walks `properties` in order to build the OSC arg tuple.
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "track_index": {"type": "integer", "minimum": 0},
            },
            "required": ["name", "track_index"],
        },
        "output_keys": ["loaded"],
    },
    {
        "name": "browser_load_audio_effect",
        "description": "Load an audio effect from the Live browser onto the given track.",
        "osc_address": "/live/browser/load_audio_effect",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "track_index": {"type": "integer", "minimum": 0},
            },
            "required": ["name", "track_index"],
        },
        "output_keys": ["loaded"],
    },
    {
        "name": "browser_load_to_slot",
        "description": "Load a browser item into a specific track/slot.",
        "osc_address": "/live/browser/load_to_slot",
        "inputSchema": {
            "type": "object",
            # PR #194 signature: (category, name, track_index, slot_index)
            # — vendor/AbletonOSC/abletonosc/browser.py load_to_slot.
            "properties": {
                "category": {"type": "string", "minLength": 1},
                "name": {"type": "string", "minLength": 1},
                "track_index": {"type": "integer", "minimum": 0},
                "slot_index": {"type": "integer", "minimum": 0},
            },
            "required": ["category", "name", "track_index", "slot_index"],
        },
        "output_keys": ["loaded"],
    },
]


def tools_list_response() -> list[dict[str, Any]]:
    """Returns the public ``tools/list`` shape (no internal `osc_address` /
    `output_keys` fields) — exactly what an MCP client sees."""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "inputSchema": t["inputSchema"],
        }
        for t in TOOLS
    ]


def tool_by_name(name: str) -> dict[str, Any] | None:
    for t in TOOLS:
        if t["name"] == name:
            return t
    return None
