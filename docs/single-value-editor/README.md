# Single-value plugin editor — design drafts for #310

**Recommendation:** Keep the #310 overview and quick Tweak1 edits. Let a generic plugin with exactly one eligible editable parameter open a focused editor directly, with the plugin title and **Back / Bypass / Reset** footer. Share the editor body with parameter drill-ins where behavior matches; keep the existing enum popup until a separate migration. Don't infer a “special” parameter from LV2 port order.

## Player stories

Manual sources: `using/navigation.md` (deep edit, tap tempo, v2), `using/plugins.md` (pinned controls and numbered badges), `using/mod-ui.md` (MIDI ranges, persistence, snapshots, files), `plugins/digital-delay.md` (ZamDelay settings), and `src/_data/plugins.json` (installed collection and plugin descriptions).

| As a player, I want… | What I'd try on the pedal | Where it overlaps |
|---|---|---|
| To set a sound by ear but see the exact value when I look down. | Increase System Compressor Release, then sweep LowPassFilter Freq; hear each change without confirming it. | Same editing path as quick Tweak1 adjustments; only the presentation changes. |
| To land exactly on a repeatable stepped setting. | Set MDA Degrade to 8 bits, then switch LowPassFilter Order to 2. | Whole numbers and labeled choices both detent, but Order sends `1` when the screen says `2`. |
| To read a choice before changing what I hear. | Turn from Port 1-2 to Port 3-4 on MIDI SwitchBox 2C before routing MIDI there. | Turn previews; click applies. Tick spacing represents option order, not distance between wire values. |
| To compare a setting without accidentally bypassing the whole effect. | Switch ZamDelay Sync BPM Off/On, then separately compare the dry chain with the Bypass footer. | A toggle is a persistent parameter; Bypass is plugin-wide; a trigger like Loopor Undo is neither. |
| To lock repeats to the drummer and know why a tap isn't working. | Put Bollie Delay in MOD/Host mode; use footswitch D in tap tempo mode. The separate User-Tempo setting shouldn't appear to change host BPM. | Shares live updates with ordinary values, but tempo source and routing matter more than the range. |
| To move between song sections without the LCD showing stale values. | While focused on a value, recall a snapshot via A/B or edit in MOD-UI. The open editor and its overview must agree without writing the change back. | Same story for MIDI/expression or another encoder. Keep full declared range separate from any mapped sweep. |
| To edit with only NAV, and to know what Back and Reset do. | On v2, open a value, turn to hear the change, and leave without saving. Return to the same row if coming from the overview. | NAV acts on the selected widget, not a raw panel binding. Back is not Undo or Save; snapshot creation and pedalboard persistence stay separate. |

## Device inventory

The first drafts used real installed ports, but they were **not** evidence of single-parameter plugins. MDA Degrade Quant, System Compressor Mode, LowPassFilter Order, and ZamDelay Sync BPM are controls on multi-parameter plugins. The revised drafts distinguish those references from verified single-control examples.

The scanner found **685 plugin URIs**, **57 with exactly one raw control input**, and **59 with exactly one control input after the LV2 visibility filter**. Applying the proposed direct-entry rules and this checkout's customizations leaves **56 candidates**. These are metadata matches, not an allowlist.

| Value type | Candidates | Verified example |
|---|---:|---|
| Linear/default | 29 | Gain → Level |
| Logarithmic | 3 | Spectrum Analyzer → Response Time |
| Integer | 2 | MIDI Channelize → Channel, once Freewheel is hidden |
| Enumeration | 18 | MIDI SwitchBox 1-3 → Target |
| Toggle | 4 | Guitar Midi → Polyphonic Detection |

All 18 eligible enums are channel or port selectors: three offer **Any + 01–16**, one offers **01–16**, and 14 are two- or three-choice port/switch selectors. The densest case is 17 ticks across 220 px (13.75 px spacing); the longest labels are `Port 1-2` and `Port 3-4`. Prose choices like amsynth Filter Slope and compressor modes occur only on multi-control plugins, not on the direct-entry path.

Reproduce from this checkout. The device pass uses the system `python3-lilv`, reads installed bundles, and sorts by plugin URI and LV2 port index. The second pass applies this checkout's registry without requiring it on the pedal.

```sh
ssh pistomp@pistomp.local 'cd ~/pi-stomp && /usr/bin/python3 - --all' \
  < tools/scan_lv2_controls.py > lv2-device.json
PYTHONPATH=. uv run python tools/scan_lv2_controls.py \
  --apply-customizations lv2-device.json > lv2-candidates.json
jq -r '.plugins[] | select(.direct_editor_candidate) | [.name, .uri] | @tsv' \
  lv2-candidates.json
```

- **Already hidden:** `notOnGUI`; designated host ports such as enable, freewheel, and host BPM; redundant parameters listed by plugin URI. Both Downsamplers qualify after their curated Bypass is hidden. Don't hide controls by symbol name globally.
- **Don't auto-promote:** trigger ports, tap-tempo controls until their interaction is defined, plugins with writable Patch properties or custom panels, and fixed/invalid ranges or enums without two distinct choices. Level Meter's control is an action; Cabinet Loader and IR loader cabsim each have a scalar control **and** an asset. Never hide an action or asset merely to manufacture a single-value plugin.
- **Review before enabling:** Sawtooth and Square advertise a 440 Hz default with a maximum of 0.5 Hz. The scanner reports the metadata; the candidate flag does not clear these for promotion. Lilv also reported a parse error in the device's `compressor.lv2/compressor.ttl`. Two device scans produced byte-identical JSON; scoped Pyright reported zero errors.

## 320 × 240 drafts

Static proposals rendered with uilib Dialog, Menu, category schemes, fonts, and footer. The continuous, toggle, tempo, and action proofs use the manual's LCD backdrop. Regenerate the detent, host comparison, and popup proofs with `SDL_VIDEODRIVER=dummy PYTHONPATH=. uv run python tools/draw_single_value_proof.py`. Display values are illustrative.

Keep the **16 pt regular** value font and the arc dial's fixed cap-height baseline. **Yellow means NAV focus, not “applied.”** Use it on the focused readout and graph fill, tick, or On/Off pill. When focus moves to a footer button, return the value to white and use the existing yellow reticule on the button.

### Numeric

![Linear and logarithmic LCD drafts](ranges.png)

- **Linear / log:** Give the 220 px graph equal **18 px side margins** and align the endpoint labels to the field. Linear starts at 1, 2, 3 px; only log retains its existing 3 px minimum. The [8× coverage crop](proof-coverage.png) shows fractional tops with the original colors and 1 px stroke. Sides and bottom stay pixel-aligned. Below 1 px, the bar fades across its full width. Reuse the edit path's normalization and log fallback.

### Choices and detents

![Two port groups in a grid, 17 channel choices on a line, and integer steps](choices.png)

- **Named choices:** Port groups aren't a number line. Use one row of two equal columns for `Port 1-2` and `Port 3-4` so both names are visible before turning. Invert the applied cell like a pedalboard tile; use a yellow reticule for NAV focus, independently of the fill. No checkmark or duplicate readout.
- **Ordered steps:** Use one tick per integer step or declared scale point on channel selectors. Position enum ticks by choice **index**, not raw LV2 value. Use a 1 px inactive tick and a tall, 3 px applied tick. For integers too dense to draw individually, keep the exact readout and endpoints without individual ticks.
- **Endpoint labels:** Print only the first and last labels below the line. Center the first label's first glyph and the last label's last glyph on the outer ticks, so the line points through the `A` in `Any` and the `6` in `16`. Keep the current value and units (`8 bits`) above the line.

### States and tempo

![Toggle and tempo LCD drafts](states.png)

- **Toggle:** Use an analytically drawn pill and an explicit regular-weight On/Off label. In the proof the pill is 2 px lower than the previous pass; the label is 4 px lower, adding 2 px of space beneath the pill. Use the actual endpoints. A two-choice enum retains its LV2 labels.
- **Tap tempo:** Bollie Delay has separate `tempo_host`, `tempo_user`, and `tap` ports and a mode that chooses among them. The designated host BPM port is already hidden; `tempo_user` is a normal numeric control. Neither is a single-control example. The installed single-control example is avocado: MOD-UI marks its Time port `tapTempo`, but its range is **10–250 ms**. Show milliseconds, not BPM. Metadata alone doesn't authorize a new NAV tap action or global transport binding.
- **Chrome:** no instructional subtitles. Use the production `small` font and standard vertical centering for Back / Bypass / Reset.

### Looper action grids

![Loopor and LoopJefe action grids](exceptions.png)

Use the shared grid with the existing action font and button shapes. Center each row, including the last partial row; wrap at a word boundary to preserve padding (Loopor's **Reset / loop**). Installed Loopor exposes Activate, Dub, Undo, Redo, and Reset as triggers, alongside Threshold and Dry Amount. LoopJefe's `advance` and `reset` are momentary actions; don't invent separate Record/Play/Dub ports. The `~/dev/loopjefe` checkout wasn't available, so the draft references this repo's `feat/loopjefe` integration branch. Classify triggers before toggles, and only fire on explicit activation. **Reset loop** is an action, distinct from the footer's parameter **Reset**.

## NAV focus is separate from the applied value

![Enum preview, apply, then Back, Bypass and Reset](focus-traversal.png)

- **Turn:** Each declared enum choice is a NAV stop, in order, followed by **Back → Bypass → Reset**. On the line the readout follows focus in yellow; a preview tick is short and yellow while the applied tick stays tall and white. In the grid only the reticule moves. No write on turn.
- **Click:** Apply the focused choice and keep the plugin editor open. On the line, coincident focus and applied value use one tall yellow tick. In the grid, move the inverted fill to the applied cell; the reticule stays with focus. MOD-UI remains authoritative; echoes and external edits update the applied marker without committing the preview.
- **Leave the detents:** Drop the preview, show the applied readout and tick in white, and move the yellow reticule to the footer. End labels stay muted. Active Bypass keeps its orange fill independently of focus; momentary actions never get an applied marker.
- **Integer, continuous, and toggle editors:** Keep the focused yellow and unfocused white treatment; don't give the editor a second surrounding reticule. Route edits and footer traversal through normal selection dispatch, never raw NAV. Show a Tweak badge only if that encoder owns the edit.

## Share the body, not the dialog

![The same choice body with plugin chrome and future parameter chrome](editor-contexts.png)

Extract a reusable parameter editor body from `Parameterdialog`, not another dialog. The body renders from `Parameter` / `EditContext` and reuses the step and commit paths. It does not own a second applied value. Have the host provide the available bounds and chrome.

- **Plugin host:** Plugin title, parameter subtitle (e.g. **TARGET**), and **Back / Bypass / Reset**. This is already the deepest view. Reset retains its current plugin-wide scope, excluding bypass.
- **Parameter host:** Parameter in the title, no duplicate subtitle, and existing Close or timeout behavior. Preserve the existing **270 × 130 body** and its current layout on extraction; don't resize existing dialogs or refresh their snapshots for this proof.
- **Scope:** The parameter frame proves a future host fit, not a switch in behavior. Multi-control enum/toggle drill-in still uses `_open_parameter_menu` → `draw_selection_menu` with auto-dismiss. Migrating it to the shared body is a separate decision.

## Keep the check in value-list popups

![Clock Source with left-aligned labels, a right-aligned check, and independent NAV focus](selection-popup.png)

For generic value pickers like Clock Source, propose the plugin menu's left-aligned rows with a fixed right-hand check for the applied value. The label doesn't move and the yellow reticule can surround a different row. Keep click-to-apply and auto-dismiss. This is a shared picker styling proposal, not a production change to Clock Source or today's enum drill-in.
