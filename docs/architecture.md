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

*Which* effect a given control fires is declared data, resolved by precedence, not per-panel `if` chains: each control class (nav, volume, tweak encoder, pot/expression, footswitch) has a fixed chain of contexts consulted top-down (open panel → blend → pedalboard — nav is the one axiom, unbindable by any context), and the winning declaration is what fires. This covers encoder rotation, encoder longpress, and footswitch press and longpress. A footswitch longpress first asks `FootswitchChords` which row it is for: a chord's, the footswitch's own, or none. This is also the single source badges render from, so a badge is never shown for a binding that isn't actually live.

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

## Configuration Overlay

`pistomp.config.resolve(default_cfg, bundle)` runs at pedalboard load. It lays each file over the ones before it, so later ones win:

| | Old file | New file |
|---|---|---|
| **Device** | 1. `~/data/config/default_config.yml`, written by firstboot from `setup/config_templates/` | 2. `~/data/config/device.yml` |
| **Pedalboard** | 3. `{bundle}/config.yml` | 4. `{bundle}/pedalboard.yml` |

A pedalboard always wins over the device, even when its file is the old one: a change for the whole pedal must not overwrite a board's own choice. On a v3 whose `default_config.yml` has no chords at all, A+B and C+D change the pedalboard; `A+B: {hold: none}` in `device.yml` turns one off.

The new files hold one section per subject, and only what the player changed. `controls` is the first section. Everything else still comes from the old files, and moves one subject at a time.

**Rules for the new files.** They have no version number and no migrations, so these keep an upgrade and a downgrade safe:

1. **The old files are frozen.** We read them forever. New code never writes them or adds keys: releases 3.3.0 to 3.4.2 reject a whole file for one unknown key, and then do not start.
2. **Only add.** Never remove or rename a key or an action, or change what it means. Files in `tests/config_samples/` must load forever; add one when a release can write something new.
3. **Skip what you do not know, one setting at a time.** The layer below shows through. Never do half an action: a release that ignored `only_on` in `{cc: 20, only_on: Lead}` would send CC 20 all the time.
4. **Left out means inherit.** Off is the word `none`.
5. **Turn a file into model types, then layer.** Never merge the raw keys of two formats.
6. **Use maps with names.** They merge by name. A list replaces the whole list below it.

**To move a subject to the new files:** add its name to `_SECTIONS`, its types and parser, and a function that lays it over a `PedalboardConfig`; call that next to `adapt_controls.apply`. In the same release, change everything that writes the old setting, such as `expression-pedal.sh` in pi-gen-pistomp, or it will appear to do nothing.

**`controls` has no word for "the usual CC".** Write the number, as in `tweak3: {turn: {cc: 72}}`. A board's MIDI-learn was made with a number, so it keeps working if the defaults change. The stock ones:

| | A to D | Tweak1 to 3 | exp1 |
|---|---|---|---|
| v3 | 60, 61, 62, 63 | 70, 71, 72 (Tweak3 is the volume unless set) | 75 |
| v2 | 61, 62, 63 | 70, 71 | 77 |

**`exp1` is fitted when `device.yml` gives it a CC**, as in `exp1: {move: {cc: 75}}`, and not when it says `move: none`. A pedalboard can't add it, because an empty v3 input floats and sends noise. `Hardware.reinit` adds or removes the control, so no restart is needed. After editing the file by hand, load a pedalboard.

**`device` is the ALSA client name** from `aconnect -l`, as `midi_port` was. Case doesn't matter; the rest must match.

MOD-UI copies a board's top-level `.yml` files on Save As. pi-Stomp owns them; MOD-UI never reads them.

**MOD-UI's Controls page edits these files through us.** It sends `controls_request <id> <json>` on our WebSocket, and we answer `controls_reply <id> <json>`; `client_hello pistomp` tells MOD-UI which socket is ours. `ControlsService` (`modalapi/controls_service.py`) does the file work on a worker thread, then the handler applies the change to the loaded board and sends `controls_changed`. The page knows no control or action: `describe_controls.py` lists them, so add a new one there. All writes go through `edit_controls.save_action`, which changes one gesture and keeps comments and unknown keys.

`Hardware.reinit(PedalboardConfig)` applies the resolved config: MIDI routing, footswitch profiles, encoder type/longpress, external MIDI. It does not merge layers. A control that the resolved config does not name falls back to its base-config binding, so no state of the pedalboard before it can survive. `ControllerManager.bind(current)` builds the controller–parameter subscriptions onto the `Current`, which owns them; `current.close()` releases them.

### Config package layers

`pistomp/config/` has three layers. Each is a pure function from one type to another.

| Layer | File | Responsibility |
|---|---|---|
| File format | `schema_controls.py`, `schema_v1.py` | Parses and validates YAML. Knows only YAML structure. |
| Adapter | `adapt_controls.py`, `adapt_v1.py` | Converts file-format types to model types. Applies built-in defaults. |
| Model | `model.py` | Frozen types that the application reads. Knows nothing about YAML. |

Only the adapters change when a file format changes. The model is stable.

Editors read `schemas/*.json`. They are stricter than the reader, so an editor marks a typo that the pedal would skip. After changing `schema_controls.py`, run `uv run python -m tools.config_schemas`.

**Chords are explicit in the model** (`PedalboardConfig.chords`). The old format spells one as a longpress name that several footswitches list, so `adapt_v1` groups each layer alone. A board that redefines one footswitch neither breaks its chord nor pairs it with a footswitch the board never mentions.

**Three-valued field semantics** (old format): msgspec distinguishes `UNSET` (key absent from YAML) from `None` (explicit `null` in YAML) from a value. In `_merged_entries`, `None` means the pedalboard explicitly clears that section and the function returns `()`. `UNSET` means the pedalboard does not address that section and the function returns the base entries unchanged.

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

- **JACK clients** (`pistomp/native/`) — the tuner, metronome, compressor meter and input meter are C programs, run as subprocesses by an `AudioProcessClient`: Python there costs far more DSP load and takes seconds to start on a Pi 3. They take commands on stdin and publish through shared memory, whose structs are declared in both C and `ctypes`. `offline.py` loads their DSP without JACK for tests and tools.
- **Tuner** (`pistomp/tuner/`) — fullscreen LCD panel showing pitch; YIN pitch detection in its JACK client. Toggled by a footswitch longpress.
- **Input meter** (`pistomp/inputmeter/`, `pistomp/inputled.py`) — its JACK client publishes each period's peak on both capture ports; the LEDs show signal, near clipping and clipped.
- **Local-monitor mute** (`modalapi/jack_mute.py`) — disconnects mod-monitor from `system:playback` to silence the pi's output while other JACK clients still get signal.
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

A footswitch is a Controller that emits a switch event; the binding table decides what the press means — plugin :bypass (`ParamEffect`), preset change (`PresetEffect`), tap tempo (`TapTempoEffect`), or MIDI-CC toggle (`MidiCcEffect`). `Modhandler. _handle_footswitch` resolves the table and fires via `_fire_row`. Config overlay per pedalboard can change MIDI CC, relay binding, preset, color, longpress, and chords.

**Chords** let two or more footswitches held together fire one action (`next_pedalboard`, `toggle_tuner_enable`, a snapshot, a MIDI CC, …). Each has its own LONGPRESS row, keyed by `chord_key`. `FootswitchChords`, owned by the handler, decides from physical hold state which row a longpress fires.

### Encoders (`pistomp/encoder.py`, `pistomp/encoder_controller.py`)

`Encoder` is the raw quadrature decoder; `EncoderController` is the Controller wrapping it (quantizer, parameter, absorbed push-button). The handler routes nav and volume by type; every other rotation emits a MIDI CC via `_emit_midi()` — the sole transport to mod-host, which applies its MIDI-learn mapping on receipt. The binding table is still resolved (for badge shadow-state), but the effect type no longer branches the response: `ParamEffect` and `MidiCcEffect` are both paint-only for encoder turns. Local `parameter.value` is written so reactive observers repaint; `display_parameter_value` keeps the dialog alive. Encoder longpress resolves a row built from its configured longpress via the same table, fired by `Modhandler._fire_row`.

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
