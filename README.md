# ableton-mcp

OwlDuet companion daemon: Streamable-HTTP MCP front for [AbletonOSC](https://github.com/ideoforms/AbletonOSC) (UDP).

This daemon mediates between the OwlDuet Flutter app (over HTTP/MCP) and Ableton Live (over UDP/OSC via the AbletonOSC remote script). Architecture:

```
Flutter app  ──HTTP/MCP─▶  ableton-mcp daemon  ──UDP/OSC─▶  AbletonOSC (in Live)
                            (this repo)               (third_party/AbletonOSC)
```

ADC-IMPLEMENTS: ADC_022_ABLETON_OSC_INTEGRATION (`<adc-022-impl-06>`)

## Run

```bash
# Production mode — talks to live AbletonOSC on UDP 11000/11001
ableton-mcp serve --port 11080

# Mock mode — no UDP socket, returns canned tool replies
ableton-mcp serve --port 11080 --mock

# Dump tools/list and exit (used by the binding generator)
ableton-mcp dump-tools
```

## Tool catalogue

The daemon exposes a curated subset of AbletonOSC's address space with `<module>_<verb>_<rest>` naming, e.g. `song_set_tempo`, `track_get_armed_tracks`, `clip_slot_fire`, `browser_load_instrument`. PR #194 browser endpoints are included.

Listener subscriptions (`*_start_listen` / `*_stop_listen`) are intentionally NOT exposed in v1 (see `<adc-022-impl-12>`).

## Errors

| JSON-RPC code | Meaning |
|---|---|
| -32001 | Live not reachable (initial /live/test ping failed) |
| -32002 | Unknown OSC address |
| -32003 | Argument mismatch |
| -32004 | OSC reply timeout |
