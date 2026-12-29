# pi-Stomp Architecture

Reference for how the system fits together. Read when you need the map; the code is the source of truth when they disagree.

## Concepts

pi-Stomp is python software that runs on a raspberry pi and acts as a hardware controller for MOD-UI. MOD-UI is a virtual pedalboard webapp that wraps mod-host, which hosts LV2 plugins (effects). It runs all this on top of JACK (audio routing).

In addition to displaying graphics on a 320x240 16-bit LCD, it also reads physical controls (footswitches, encoders, knobs, expression pedals), sends them as MIDI CCs via ALSA's virtual MIDIThrough port, and reflects state back from MOD-UI to the LCD.

The software is structured around a polling loop that reads hardware at a 10ms cadence, drains inbound WebSocket messages at the same rate, and delegates slower work (LCD refresh, MOD sync, WiFi) to progressively-longer intervals.

Two hardware variants (v2/v3) share a common `Hardware` base class, switched via YAML. `modalapi/modhandler.py` is the "business logic" brain for both; it subclasses `Handler`.

## Entry Point & Polling Loop

`modalapistomp.py` initializes the system and enters a polling loop:

```
1. Parse CLI args (log level, host type)
2. Initialize audio card (early for audio pass-through)
3. Open MIDI output via rtmidi (first port = ALSA MIDI Through on device)
4. Load default config → determine hardware version
5. Create handler (Modhandler) via Handlerfactory
6. Create hardware (Pistompcore / Pistomptre) via Hardwarefactory
7. List pedalboards from mod-ui
8. Load current pedalboard → reinit hardware → bind controllers
```

The loop runs every 10ms, with slower tasks at multiples:

| Period | Call | Purpose |
|--------|------|---------|
| 10ms | `poll_controls()` | Read all hardware inputs |
| 10ms | `poll_ws_messages()` | Drain inbound WebSocket |
| 20ms | `poll_indicators()` | Show input peaks on the input LEDs |
| 20ms* | `poll_lcd_updates()` | Render LCD |
| 1000ms | `poll_modui_changes()` | Check `last.json` mtime, banks mtime |
| 2000ms | `poll_wifi()`, `poll_bluetooth()`, `poll_ethernet()` | Network status |
| 60s | `poll_system_info()` | CPU throttling, temperature |

\* LCD cadence is `period % handler.lcd_poll_divisor`: 2 ticks at the SPI clocks v2 and v3 use, 8 at 24 MHz or below.

## Hardware Version Selection

`hardware.version` (a float) in the active YAML config selects implementations via factory classes:

| Version | Handler | Hardware | Traits |
|---------|---------|----------|--------|
| 2.0–2.9 | `Modhandler` (`modalapi/modhandler.py`) | `Pistompcore` (`pistomp/pistompcore.py`) | Single encoder, color LCD, relay |
| 3.0–3.9 | `Modhandler` (`modalapi/modhandler.py`) | `Pistomptre` (`pistomp/pistomptre.py`) | 4 encoders, LED strip, input LEDs |

All hardware subclasses inherit from `Hardware`, which provides `reinit(cfg)`, `poll_controls()`, SPI/ADC communication, and the `controllers` dictionary mapping `"{channel}:{CC}"` to controller objects.

The LCD is created by each hardware subclass in `init_lcd()` and injected into the handler via `handler.add_lcd(...)`. The handler owns the LCD (`handler._lcd`); the LCD receives a handler reference for UI callbacks (pedalboard selection, parameter editing, system menu).

## Input Dispatch

Every hardware input flows through one path on all hardware versions: a `Controller` reads its detector, advances its own state, packages what happened into an immutable event, and hands it to a single sink — the handler — whose `handle` cascades LCD → blend mode → its own logic. That final stage is where an event becomes an effect: emit a MIDI CC, send a WebSocket param, set audio-card volume, or drive UI navigation. There is no router class.

*Which* effect a given control fires is declared data, resolved by precedence, not per-panel `if` chains: each control class (nav, volume, tweak encoder, pot/expression, footswitch) has a fixed chain of contexts consulted top-down (open panel → blend → pedalboard — nav is the one axiom, unbindable by any context), and the winning declaration is what fires. This covers encoder rotation, encoder longpress, and footswitch short-press; the one exception is footswitch chord longpress (a 400ms windowed state machine that can't express "maybe fire later" as a declaration, so it stays as code). This is also the single source badges render from, so a badge is never shown for a binding that isn't actually live.

**Full design: `pistomp/input/README.md`.**

## MIDI Routing

MIDI is an *outcome* of input dispatch, not a parallel path. A control turns its raw reading into an event; the handler's cascade decides what that event means, and for most rotations/presses that means emitting a MIDI CC via `_emit_midi()`. This section is the transport downstream of that decision.

Emitted CCs go to a single ALSA virtual port. On the deployed system, rtmidi port 0 resolves to the "Midi Through Port-0" created by `amidithru` (ALSA client 14:0). JACK bridges this via `-X seq`:

```
Handler `_emit_midi()`  ← chosen by input dispatch
    ↓ MIDI CC via rtmidi
ALSA Midi Through (amidithru, typically client 14:0)
    ↓ JACK (-X seq)
    ├→ mod-host:midi_in (MIDI Learn for parameter control)
    └→ Available in MOD-UI for wiring to LV2 MIDI plugins
```

Controls that send MIDI:

| Control | CC Range | Notes |
|---------|----------|-------|
| Footswitches | CC 60–63 | Configurable per pedalboard |
| Encoder rotation (v3) | CC 70, 71 | Tweak encoders send on rotate |
| Expression pedal | CC 75 | When `autosync: true`, sends initial position on pedalboard load |
| Encoder buttons | — | Press dispatches a `SwitchEvent`; handler routes nav/short-press to UI, not MIDI |

By default every control emits to the virtual Through port. A control can instead be routed to an external hardware MIDI port — `hardware.external_routing` is the sole routing authority (configured per-pedalboard), consulted by the handler's `_emit_midi()` at dispatch time (`ExternalMidiManager` resolves the rtmidi port). See `modalapi/external_midi.py`.

An externally-routed encoder gets a synthetic parameter whose value is the CC value itself. `midi_range` sets that parameter's extents, and `patch_name` gives it `value_names` from a `.reabank` file in `~/data/patch-names/` (`modalapi/patch_names.py`). A parameter with `value_names` opens a `ValueMenu` instead of the bar. Names never affect what is sent.

## Configuration Overlay

Two config layers merge at pedalboard load time:

```
Default config (setup/config_templates/)
Per-pedalboard config ({bundle}/config.yml)
  ↓ pistomp.config.resolve(default_cfg, bundle)
    → merge() overlays the two YAML documents
    → adapt() applies built-in defaults and converts to frozen model types
```

`Hardware.reinit(PedalboardConfig)` applies the resolved config: MIDI routing, footswitch profiles, encoder type/longpress, external MIDI. It does not merge layers. A control that the resolved config does not name falls back to its base-config binding, so no state of the pedalboard before it can survive. `ControllerManager.bind(current)` builds the controller–parameter subscriptions onto the `Current`, which owns them; `current.close()` releases them.

### Config package layers

`pistomp/config/` has three layers. Each is a pure function from one type to another.

| Layer | File | Responsibility |
|---|---|---|
| File format | `schema_v1.py` | Parses and validates YAML. Knows only YAML structure. |
| Adapter | `adapt_v1.py` | Converts file-format types to model types. Applies built-in defaults. |
| Model | `model.py` | Frozen types that the application reads. Knows nothing about YAML. |

Only `adapt_v1.py` changes when the file format changes. The model is stable.

**Three-valued field semantics**: msgspec distinguishes `UNSET` (key absent from YAML) from `None` (explicit `null` in YAML) from a value. In `_merged_entries`, `None` means the pedalboard explicitly clears that section and the function returns `()`. `UNSET` means the pedalboard does not address that section and the function returns the base entries unchanged.

Config files:
- `/home/pistomp/data/config/default_config.yml` (written by firstboot from templates)
- `{pedalboard_bundle}/config.yml` (per-pedalboard overlay)

## MOD Integration

REST for pedalboard/snapshot operations, WebSocket for live bypass, parameter and tempo state. MOD-UI is the single writer; we emit, paint optimistically, and reconcile against its echo. **Full protocol, including the paths that get no echo: `docs/mod-ui.md`.**

## Pedalboard Data Loading

mod-ui parses the bundle's TTL; `Pedalboard.hydrate` reads the result over REST and builds `Pedalboard` → `Plugin` → `Parameter` objects. Binding maps each plugin's MIDI bindings to `controllers["{channel}:{CC}"]`, linking hardware controls to plugin parameters.

Change detection: `FileChangeMonitor` watches `/home/pistomp/data/last.json` mtime. When MOD-UI writes it (pedalboard change), pi-Stomp reloads the pedalboard and syncs hardware. Banks are watched similarly via `banks.json` mtime.

## Blend Mode

Blend mode interpolates between snapshots based on analog input position. Configured per-pedalboard in `config.yml`.

On pedalboard load, `SnapshotManager.sync_blend_snapshots()` creates or updates the snapshot entries in MOD, then `BlendMode.prepare()` pre-computes diff maps for every parameter between stops. During the 10ms polling loop, the active `BlendMode` reads its input controller and sends only parameters whose values have actually changed — MIDI-bound parameters are automatically excluded to prevent conflicts with CC control.

Blend is also a `BLEND`-kind layer in the input-dispatch `ContextStack` (see Input Dispatch above): `Modhandler` rebuilds a `_blend_layer` after every activate/deactivate, keyed by the attached controller's `"{channel}:{CC}"` identity, holding a `BlendEffect` row. Because `VOLUME`/`TWEAK`/`ANALOG`'s chains all consult `BLEND` above `PEDALBOARD`, a blend-claimed control now correctly wins over — and visibly shadows, rather than silently kills — a co-located MIDI-learned pedalboard parameter.

The blend system is in `blend/`.

## Auxiliary Subsystems

Smaller pieces the loop drives, each self-contained — start at the named file:

- **JACK clients** (`pistomp/native/`) — the tuner, metronome, equalizer, compressor meter and input meter are C programs, run as subprocesses by an `AudioProcessClient`: Python there costs far more DSP load and takes seconds to start on a Pi 3. They take commands on stdin and publish through shared memory, whose structs are declared in both C and `ctypes`. `offline.py` loads their DSP without JACK for tests and tools.
- **Tuner** (`pistomp/tuner/`) — fullscreen LCD panel showing pitch; YIN pitch detection in its JACK client. Toggled by a footswitch longpress group.
- **NAM Capture** (`pistomp/nam/`) — records an external pedal between Out2 and In2. The panel only shows `engine.status()`; the engine's worker thread owns the JACK routing, the right channels of the codec's levels and a recorder subprocess, and puts the first two back on closing.
- **Input meter** (`pistomp/inputmeter/`, `pistomp/inputled.py`) — its JACK client publishes each period's peak on both capture ports; the LEDs show signal, near clipping and clipped.
- **Equalizer** (`pistomp/equalizer/`) — owns the way from mod-monitor to `system:playback`. While it is on, its JACK client runs x42-eq (LV2) in place of the direct connection, so anything that taps mod-monitor stays unequalized. MOD-UI doesn't know about it: to the UI it is an ordinary `Plugin` (`modalapi/equalizer_plugin.py`) whose edits the handler sends to the client.
- **Local-monitor mute** (`modalapi/jack_mute.py`) — tells the equalizer and the metronome to disconnect from `system:playback`, which silences the pi's output while other JACK clients still get signal. Every start of pi-Stomp unmutes.
- **Network managers** (`modalapi/wifi/`, `modalapi/ethernet/`) — nmcli-backed status/config polled at 2s. Blocking subprocess work runs off the UI thread.
- **Audio cards** (`pistomp/audiocard*.py`, `hifiberry.py`, `iqaudiocodec.py`) — per-card init/volume behind `audiocardfactory`.

## Data Flow

### Expression Pedal Movement

```
poll_controls() (10ms)
  → AnalogMidiControl.refresh()
    → ADC read → _clamp_endpoints() → as_midi_value() → AnalogEvent
      → handler.handle(event) → _emit_midi()
        → rtmidi port 0 → ALSA Midi Through (amidithru)
          → JACK (-X seq)
            ├→ mod-host:midi_in
            └→ MOD-UI → LV2 MIDI plugins → external devices
```

### Pedalboard Change (via MOD-UI)

```
MOD-UI writes /home/pistomp/data/last.json
  → FileChangeMonitor detects mtime change (1000ms poll)
    → reload_pedalboard(bundle)
      → hydrate() reads pedalboard/info → Pedalboard(Plugin, Parameter) objects
        → set_current_pedalboard(pb)
          → Load {bundle}/config.yml
          → hardware.reinit(cfg) — overlay config
          → ControllerManager.bind() — map controllers to parameters
          → lcd.link_data() → lcd.draw_main_panel()
          → Prepare blend modes if configured
```

### Footswitch Press → Plugin Bypass

```
poll_controls()
  → Footswitch emits SwitchEvent → Modhandler._handle_footswitch()
    → effective_table.resolve(FOOTSWITCH, key, PRESS) → ParamEffect row
    → _fire_row(): flip toggled, set LED                  # optimistic update
    → emit absolute MIDI CC (127 if toggled else 0)

mod-ui applies bypass, broadcasts via WebSocket
  → poll_ws_messages() → parse_message()
    → PluginBypassMessage → plugin.set_bypass(v)   # → set_param_value, reconciles switch
    → lcd.refresh_plugins()
```

## Component Notes

### Footswitches (`pistomp/footswitch.py`)

A footswitch is a Controller that emits a switch event; the binding table decides what the press means — plugin :bypass (`ParamEffect`), preset change (`PresetEffect`), tap tempo (`TapTempoEffect`), or MIDI-CC toggle (`MidiCcEffect`). `Modhandler. _handle_footswitch` resolves the table and fires via `_fire_row`; a longpress with no table row falls through to the chord resolver. Config overlay per pedalboard can change MIDI CC, relay binding, preset, color, and longpress groups.

**Longpress groups** let two footswitches held together fire a shared action (`next_snapshot`, `toggle_tuner_enable`, …) within a 400ms window. The resolver is `FootswitchChords`, owned by the handler.

### Encoders (`pistomp/encoder.py`, `pistomp/encoder_controller.py`)

`Encoder` is the raw quadrature decoder; `EncoderController` is the Controller wrapping it (quantizer, parameter, absorbed push-button). The handler routes nav and volume by type; every other rotation emits a MIDI CC via `_emit_midi()` — the sole transport to mod-host, which applies its MIDI-learn mapping on receipt. The binding table is still resolved (for badge shadow-state), but the effect type no longer branches the response: `ParamEffect` and `MidiCcEffect` are both paint-only for encoder turns. Local `parameter.value` is written so reactive observers repaint; `display_parameter_value` keeps the dialog alive. Encoder longpress resolves a `CallbackEffect` row (built from the encoder's configured longpress name) via the same table, fired by `Modhandler._fire_row`.

### Analog Controls (`pistomp/analogmidicontrol.py`)

Reads 10-bit ADC (0–1023) via MCP3008 SPI, converts to MIDI CC (0–127) using `as_midi_value()`. Threshold-based change detection prevents jitter. `_clamp_endpoints()` forces values near 0 or 1023 to exact endpoints, ensuring full-range input despite ADC noise.

Types: `KNOB` and `EXPRESSION` (config-driven). When `autosync: true`, `initialize()` reads the ADC and sends current position on pedalboard load.

### LCD System

`pistomp/lcd320x240.py` — color 320×240 display. Widget-based UI (`uilib/`, see its README for the paint system). Builder pattern constructs panels from pedalboard data. Receives handler reference for UI action callbacks. Widgets can carry a small badge (①②③, footswitch letters) showing what control edits them, always rendered from the effective binding table above — see `uilib/README.md`.

## Deployment

pi-Stomp runs on a custom Raspberry Pi OS Lite image (Debian Trixie, arm64, RT kernel) built by [pi-gen-pistomp](https://github.com/TreeFallSound/pi-gen-pistomp). The image includes JACK2, mod-host, MOD-UI, and system dependencies; pi-stomp ships as an `arm64` Debian package built from this repo at image build time. Updates ship via an apt repo hosted on GitHub Pages (full OTA design in `pi-gen-pistomp/docs/OTA.md`).

| Path | Purpose |
|------|---------|
| `/opt/pistomp/pi-stomp/` | Installed source tree (from the `pi-stomp` `.deb`) |
| `/home/pistomp/pi-stomp/` | Symlink to the above, for `deploy.sh` compatibility |
| `/opt/pistomp/venvs/pi-stomp/` | uv venv with `--system-site-packages` |
| `/home/pistomp/data/` | Runtime data |
| `/home/pistomp/data/config/` | Settings, default config |
| `/home/pistomp/data/.pedalboards/` | Pedalboard bundles |
| `/usr/lib/systemd/system/mod-ala-pi-stomp.service` | Service unit (ships in the `.deb`) |

The service runs as the `pistomp` user (not root). On first boot, `firstboot.sh` reads `/boot/pistomp.conf` for WiFi, hostname, audio settings, and hardware version (Pi 3 → v2.0, Pi 4/5 → v3.0).

Getting a working tree onto a device: `docs/deploying.md`. Packaging and releases: `docs/releasing.md`.
