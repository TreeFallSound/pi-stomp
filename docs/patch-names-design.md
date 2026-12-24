# Names and ranges for external MIDI values

Status: built, and tried on a pedal with a Source Audio C4.

## The player's problem

An encoder can already pick presets on an external pedal: on the `C4_Synth` board, encoder 1 sends CC 104 to a Source Audio C4. The LCD shows a number. The player has to remember that 1 is BladeRunnerBrass, and that 29 to 63 are empty.

With this, turning the encoder opens a list of patches with `1 BladeRunnerBrass` highlighted. A number with no name still shows as a number.

## What the player does

Put a names file on the pedal, and point a control at it:

```yaml
hardware:
  encoders:
    - id: 1
      midi_CC: 104
      midi_port: Source Audio C4 Synth
      midi_channel: 0
      patch_name: c4.reabank
```

Then say which presets suit this pedalboard, in its own `config.yml`:

```yaml
hardware:
  encoders:
    - id: 1
      midi_range: [0, 28]
```

The first question when picking a preset is what the pedalboard supports. On this C4, 0 to 28 keep a clean signal on Output 2, and 64 to 100 don't. A board wired for the clean split sets `[0, 28]`; one that wants stereo sets `[64, 100]`. The encoder then can't reach a preset that the board can't use.

Files live in `~/data/patch-names/`, which Backup and Restore already cover. The setting belongs to the control, not the port: only CC 104's values are preset numbers, and another CC on the same port is just a level.

## File formats

- **`.reabank` first.** Plain text: a `Bank` line, then `number name` lines. Easy to write by hand, and `c4.py names` generates one.
- **`.midnam` later**, for the ready-made library of other gear.

Only the first bank is used in version one. Lines that don't parse are skipped with a warning.

## How it fits

| Layer | Change |
| --- | --- |
| `pistomp/config/schema_v1.py` | `patch_name` and `midi_range` on `EncoderEntry` |
| `pistomp/config/model.py`, `adapt_v1.py` | The same two on `EncoderBinding` |
| `modalapi/patch_names.py` | Reads a file into names by number |
| `pistomp/controller_manager.py` | Gives the names and range to the parameter it creates |
| `common/parameter.py` | `Parameter` holds optional `value_names` |
| `uilib/value_menu.py` | The list: an ordinary menu whose highlighted row is the value |
| `modalapi/modhandler.py` | Sends an external parameter's value as the CC, unscaled |

**Names only change what the LCD shows.** The parameter stays an integer, and a wrong or missing file can never send a wrong number.

**The range changes what can be sent.** It limits the knob; it must not stretch it. `Controller.to_midi` scales a parameter's range onto 0–127, which would turn 28 into 127, so an external parameter skips it: its value already is the CC.

With a range, the starting value is the lowest number instead of 64.

**The list steps like any other menu**, so it wraps at the ends, for the knob and NAV alike. Clicking either closes it. Without names, the bar opens as before.

**Check for `midi_port` after merging, not per file.** Both settings only make sense on a control routed to a device, but a board may set just `midi_range` and inherit the port from the global config.

## When things go wrong

- File missing or empty: warn, and open the bar with numbers.
- `midi_range` or `patch_name` on an encoder with no `midi_port`: warn, and ignore both.
- Value not in the file: show the number.
- Device unplugged: no change from today.

## Not in version one

- Reading names from the device.
- Choosing a preset when the pedalboard loads. A board can already do this with an `external_midi` message, the same way it engages or bypasses the device.
- Skipping numbers that have no name, or more than one range per control.
- Banks, and program change messages. Controls send CCs today.
- Footswitches and expression pedals.

## Decided

- Each click still sends its number, so the device loads every preset you pass.
- Names appear in the list only, not on the main screen's tile.

## Open questions

1. How does pi-Stomp learn the C4's current preset? It never asks. The knob starts at 64 on every pedalboard load, so the first click sends 63 or 65. With a range, it starts at the bottom instead.
2. How do names get updated after a reorder: copied by `c4.py`, or by hand?
