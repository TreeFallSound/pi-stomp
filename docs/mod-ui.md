# Talking to MOD-UI

How we send to mod-ui and mod-host, and what comes back. Read before touching `websocket_bridge.py`, `ws_protocol.py`, or anything that commits a parameter. The full wire-message table lives in `pistomp-manual/src/developers/websocket-bridge.md`; REST add/connect/save is in `pistomp-manual/src/plugins/choosing-pedals/build.md`.

## Traps

- **Snapshot loads broadcast only deltas** against mod-ui's own cache; pedalboard loads and connect dumps rebroadcast unconditionally. Reselecting a *board* is a full resync. Reselecting a *snapshot* is not.
- **A UI bypass of a footswitch-less plugin gets no echo**, so that path must update local state itself. A footswitch-bound plugin does get one. The asymmetry is one of *transport*, chosen by `_sink_for`, and it is deliberate. Dispatch carries no such fork; never fake a press to reach the wire (see `_fire_row`). Details under *Outbound*.
- **A switch's CC carries only the two ends of the binding range.** A UI edit that lands between them has no CC code, so `_publish_switch_cc` sends it over the WebSocket — else mod-host answers an endpoint against a screen showing the real value. Pinned by the endpoint pair in `tests/v3/test_sink_routing.py`.
- **Only mod-ui's `loading_start` may raise `_is_pedalboard_loading`.** An unclosed window silently refuses every send for the rest of the session, and `commit` then rolls each edit back on screen. Details under *Outbound suppression during a load*.
- **Send form and echo form differ.** We send `param_set /graph/{id}/{sym} {v}`; both broadcast paths come back as `param_set /graph/{id} {sym} {v:%f}`.

## Transports

**REST** (`localhost:80`) for whole-board operations and reads:

| Route | Use |
|---|---|
| `reset`, then `pedalboard/load_bundle/` | Change pedalboard |
| `pedalboard/save` | Save the pedalboard |
| `snapshot/load` | Change snapshot |
| `pedalboard/transport/set_sync_mode/` | Clock source |
| `pedalboard/list`, `pedalboard/info/`, `effect/get` | Read boards and plugin metadata |
| `snapshot/list`, `snapshot/name`, `get_bpm` | Read snapshots and tempo |

Blend snapshots are written straight to the bundle's `snapshots.json`; the `snapshot/list` call that follows is meant to make mod-ui reload it.

**WebSocket** (`ws://localhost:80/websocket`) for live state — bypass values, parameter values, and tap-tempo BPM.

The WebSocket bridge (`AsyncWebSocketBridge`) runs a daemon thread with exponential-backoff reconnection. Outbound messages go into an unbounded queue; inbound messages are drained by `poll_ws_messages()` on every tick. `output_set` meter/scope messages are dropped at reception.

## Inbound messages

| Pattern | Typed message | Effect |
|---------|---------------|--------|
| `param_set …/:bypass v` | `PluginBypassMessage` | Set bypass, redraw |
| `param_set …/{sym} v` | `ParamSetMessage` | `Plugin.set_param_value`: cache value + mirror onto any bound control |
| `add {inst} … {bypassed} …` | `AddPluginMessage` | Connect/reconnect dump and live add; bypass in field 4, optional final live instance id |
| `loading_end {snapshot}` | `LoadingEndMessage` | Stash snapshot index for file-watch path |
| `pedal_snapshot {id} {name}` | `PedalSnapshotMessage` | In-board snapshot change |

`ws_protocol.py` parses raw text into typed dataclasses — plus several recognized-but-mostly-ignored kinds (`LoadingStartMessage`, `SizeMessage`, `AddHwPortMessage`, `TrueBypassMessage`, `MidiMapMessage`, …); anything else becomes `UnknownMessage`. `ping` messages receive a `pong` reply; `data_ready` messages are echoed back.

## Outbound: emit, then reconcile

MOD-UI stays authoritative for bypass/parameter state, but pi-Stomp updates its own indicators optimistically so the UI stays responsive; the inbound echo carries the absolute current value and reconciles if it ever differs.

- **Footswitch**: the binding table resolves the press to a `ParamEffect` (plugin :bypass), `PresetEffect`, `TapTempoEffect`, or `MidiCcEffect(toggle=True)` row; `_fire_row` flips local `toggled`, updates the LED, and sends an absolute MIDI CC. mod-host applies it and echoes `param_set` to all clients (including us), where `plugin.set_param_value()` reconciles cached state and redraws the LCD. Optimism matters because mod-host gates its feedback stream on the `data_finish`/`output_data_ready` handshake — a backgrounded mod-ui browser tab can delay that echo by seconds, which would otherwise lag the switch.
- **Tap tempo**: Sends `transport-bpm` via WebSocket bridge.

Because the echo is absolute (not a delta), a wrong optimistic prediction is overwritten rather than compounded, and rapid presses stay correct since the CC alternates from locally-advancing `toggled`.

The outlier is a **non-footswitch UI bypass** (e.g. tapping a plugin on the LCD):

1. WS `send_parameter`
2. mod-ui calls `host.bypass()`
3. `msg_callback_broadcast` **skips the origin socket** (us)
4. mod-host does NOT generate `param_set` feedback for `bypass` commands it received from mod-ui

As such, no echo arrives, and nothing will correct a local write that mod-ui never received. So this path commits (`Parameter.commit`): it writes and paints immediately, publishes over the WebSocket, and reverts if the send never left the box — during a pedalboard load, or while the bridge is not connected. A send that does leave confirms itself, so a later failed commit rolls back to it, not to the last echo.

A footswitch-bound plugin differs only in transport: `_sink_for` finds the bound `Footswitch` and publishes the commit as MIDI CC, so mod-host's echo reconciles it. Both are one commit on `:bypass`, and the keycap and LED follow from `StatefulController`'s on_commit subscription rather than from having run a press. The UI never fakes a press — the row that wins that switch need not be the bypass.

That CC has two codes, so it reaches only the two ends of the binding range (the min/max of mod-ui's advanced MIDI-learn menu, which is what a press alternates between). `_publish_switch_cc` sends anything between them over the WebSocket instead. The choice is made at publish time, not in `_sink_for`, which runs before the commit writes the value.

## Refused sends

`command_queue` is unbounded — never drops blend-mode messages. `send_parameter` and `send_bpm` refuse only one condition: the bridge holds no live connection. There is no write-buffer measurement — that number counts bytes our own asyncio transport has not handed to the kernel, so it reports nothing about what mod-ui has processed.

A `False` return means the value never left, so `commit` reverts it. Every UI edit does this, panels included: the audio did not change, so a screen that kept the new number would disagree with the player's ear and nothing else would say why. The refusal is not retried — the knob visibly does nothing, which is what happened. `_publish_plugin_param` and `_publish_bpm` refuse on a dead bridge or a board load (below); `_publish_cc` refuses the board load alone, MIDI being fire-and-forget. The audio card always lands.

A reconnect empties the queue, so a send accepted as the socket drops is still lost. The window is one tick wide and closing it needs a queue that survives a reconnect.

The worker keepalives at `PING_INTERVAL_S` with no ping timeout. Tornado answers a PING inline on the ioloop that `Host.load` blocks, so `ws.latency` measures that stall directly and the stats line logs its peak. A finite timeout would drop the socket during a long board load and the reconnect would empty the queue, so a mod-ui that is alive but never reads leaves `connected` true.

## Outbound suppression during a load

`loading_start` .. `loading_end` brackets mod-ui replaying a whole graph at us — a board load, or the connect dump on every WebSocket connect. While it is open, inbound graph messages are replay rather than news, and outbound parameter sends are refused — `_publish_plugin_param`, `_publish_cc` for a bound encoder or analog control, and `set_mod_tap_tempo` for the transport BPM, which the tap-tempo footswitch also reaches directly. `set_current_pedalboard` also clears the flag, as the point where we have caught up with the board mod-ui loaded; that covers the one case mod-ui abandons its own window, an aborted load returning before `loading_end`. Nothing else may raise it: a window that nothing closes refuses every send for the rest of the session.

## Driving mod-ui by hand

On the device:

```bash
curl -X POST http://localhost:80/pedalboard/load_bundle/ \
  -d 'bundlepath=/home/pistomp/data/.pedalboards/AmpBud.pedalboard'

curl -s http://localhost:80/pedalboard/list | python3 -m json.tool
```
