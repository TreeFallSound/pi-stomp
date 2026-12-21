# Single-value plugin editor — design drafts for #310

**Recommendation:** Keep the #310 overview and quick Tweak1 edits. Let a generic plugin with exactly one eligible editable parameter open a focused editor directly, with the plugin title and **Back / Bypass / Reset** footer. Share the editor body with parameter drill-ins where behavior matches; keep the existing enum popup until a separate migration. Don't infer a “special” parameter from LV2 port order.

## Player stories

Manual sources: `using/navigation.md` (deep edit, tap tempo, v2), `using/plugins.md` (pinned controls and numbered badges), `using/mod-ui.md` (MIDI ranges, persistence, snapshots, files), `plugins/digital-delay.md` (ZamDelay settings), and `src/_data/plugins.json` (installed collection and plugin descriptions).

| As a player, I want… | What I'd try on the pedal | Where it overlaps |
|---|---|---|
| To set a sound by ear but see the exact value when I look down. | Increase System Compressor Release, then sweep LowPassFilter Freq; hear each change without confirming it. | Same editing path as quick Tweak1 adjustments; only the presentation changes. |
| To land exactly on a repeatable stepped setting. | Set MDA Degrade to 8 bits, then switch LowPassFilter Order to 2. | Whole numbers and labeled choices both detent, but Order sends `1` when the screen says `2`. |
| To browse named choices before changing what I hear. | Move NAV focus from Port 1-2 to Port 3-4, then click to route MIDI there. | NAV rotation only moves focus in a choice grid. Tweak1 applies a new route immediately without moving focus. |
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

Static proposals rendered with uilib Dialog, Menu, category schemes, fonts, and footer. The continuous, toggle, tempo, and action proofs use the manual's LCD backdrop and show unbadged chrome. Regenerate the choice, detent, host comparison, and popup proofs with `SDL_VIDEODRIVER=dummy PYTHONPATH=. uv run python tools/draw_single_value_proof.py`. Display values are illustrative.

Keep the **16 pt regular** value font and the arc dial's fixed cap-height baseline. **Yellow marks NAV focus.** Color the parameter subtitle yellow when any part of its editor has focus, including an individual choice. On numeric or toggle editors, also color the focused readout and graph fill, tick, or pill yellow. When focus moves to a footer button, mute the subtitle, return the readout to white, and use the existing yellow reticule on the button.

### Numeric

![Linear and logarithmic LCD drafts](ranges.png)

- **Linear / log:** Give the 220 px graph equal **18 px side margins** and align the endpoint labels to the field. Linear starts at 1, 2, 3 px; only log retains its existing 3 px minimum. The [8× coverage crop](proof-coverage.png) shows fractional tops with the original colors and 1 px stroke. Sides and bottom stay pixel-aligned. Below 1 px, the bar fades across its full width. Reuse the edit path's normalization and log fallback.

### Choices and detents

![Two port groups in a grid, 17 channel choices on a line, and integer steps](choices.png)

- **Named choices:** Port groups aren't a number line. Use one row of two equal columns for `Port 1-2` and `Port 3-4` so both names are visible before turning. Applied-only is white fill with dark text; focus-only is a yellow outline with neutral fill; applied-and-focused is yellow fill and outline with dark text. Bring the grid closer to the footer without changing the other editor layouts. No checkmark or duplicate readout.
- **Ordered steps:** Use one tick per integer step or declared scale point on channel selectors. Position enum ticks by choice **index**, not raw LV2 value. Use a 1 px inactive tick and a tall, 3 px applied tick. For integers too dense to draw individually, keep the exact readout and endpoints without individual ticks.
- **Endpoint labels:** Print only the first and last labels below the line. Center the first label's first glyph and the last label's last glyph on the outer ticks, so the line points through the `A` in `Any` and the `6` in `16`. Keep the current value and units (`8 bits`) above the line.

### States and tempo

![Toggle and tempo LCD drafts](states.png)

- **Toggle:** One NAV stop. Click flips the pill directly and applies the opposite endpoint; no popup or confirmation. Tweak1 selects the actual endpoints without moving NAV focus. Keep the explicit On/Off label. A two-choice enum retains its LV2 labels and choice-grid interaction.
- **Tap tempo:** Bollie Delay has separate `tempo_host`, `tempo_user`, and `tap` ports and a mode that chooses among them. The designated host BPM port is already hidden; `tempo_user` is a normal numeric control. Neither is a single-control example. The installed single-control example is avocado: MOD-UI marks its Time port `tapTempo`, but its range is **10–250 ms**. Show milliseconds, not BPM. Metadata alone doesn't authorize a new NAV tap action or global transport binding.
- **Chrome:** no instructional subtitles. Use the production `small` font and standard vertical centering for Back / Bypass / Reset.

### Looper action grids

![Loopor and LoopJefe action grids](exceptions.png)

Use the shared grid with the existing action font and button shapes. Center each row, including the last partial row; wrap at a word boundary to preserve padding (Loopor's **Reset / loop**). Installed Loopor exposes Activate, Dub, Undo, Redo, and Reset as triggers, alongside Threshold and Dry Amount. LoopJefe's `advance` and `reset` are momentary actions; don't invent separate Record/Play/Dub ports. The `~/dev/loopjefe` checkout wasn't available, so the draft references this repo's `feat/loopjefe` integration branch. Classify triggers before toggles, and only fire on explicit activation. **Reset loop** is an action, distinct from the footer's parameter **Reset**.

## NAV focus is separate from the applied value

![NAV-only channel editing and immediate Tweak1 editing with footer focus](focus-traversal.png)

- **Number line and continuous controls:** The body is one NAV stop, not one stop per tick. With the plugin window open, NAV rotates through the body and **Back → Bypass → Reset**. Click the body to enter the regular parameter dialog. In that dialog, every NAV turn applies immediately; click Close to return focus to the same body. No preview tick or second confirmation. Opening or closing the editor must not itself send a parameter write.
- **Choice grid:** Each cell is an individual NAV stop, in visual order before the footer. NAV rotation only moves the reticule. Click applies that choice and leaves the window open. Tweak1 applies the next or previous declared choice starting from the applied value, not from the focused cell; it never moves NAV focus.
- **Tweak1 on v3:** Bind rotation to the single parameter for the entire plugin window, including while NAV is on Back, Bypass, or Reset. Show **①** at the top left of the plugin body even when focus is on the footer. Keep the same edit target in the nested dialog, but don't carry the plugin window's badge into it. Release the binding when leaving the editor context. No badge on NAV-only hardware.
- **State and dispatch:** Use normal NAV selection dispatch, never raw NAV bindings. Both edit paths share the commit and reconcile path. MOD-UI echoes and other external edits update the displayed applied value without a write back or a focus move. End labels remain muted; active Bypass keeps its orange fill and momentary actions have no persistent fill.

## Share the body, not the dialog

![The same choice body with plugin chrome and future parameter chrome](editor-contexts.png)

Extract a reusable parameter editor body from `Parameterdialog`, not another dialog. The body renders from `Parameter` / `EditContext` and reuses the step and commit paths. It does not own a second applied value. Have the host provide the available bounds and chrome.

- **Plugin host:** Plugin title, parameter subtitle (e.g. **TARGET**), and **Back / Bypass / Reset**. No extra dialog for grid choices. Reset retains its current plugin-wide scope, excluding bypass.
- **Parameter host:** Parameter in the title and Close, with no duplicate subtitle or plugin-window badge. The explicit NAV drill-in uses Close, not timeout. Preserve the existing **270 × 130 body** and current layouts for existing callers. Set the outer ticks 18 px from the body edges in either host, so the wider dialog gets a wider line rather than extra padding. In the subtitle-free dialog, move the readout from y=27 to y=14 and the line 6 px up, leaving more space between the readout and the tallest tick.
- **Implementation seam:** The regular numeric entry point excludes enums and toggles. Add a discrete detent body to that host for this entry path; don't feed enums through its interpolated `ParameterSteps` grid. Both NAV and Tweak1 must step through the same declared enum values, in the same order, even when the wire values are sparse.
- **Scope:** The parameter frame proves the proposed host fit, not a change to production. Multi-control enum/toggle drill-in still uses `_open_parameter_menu` → `draw_selection_menu` with auto-dismiss. Migrating that entry point is a separate decision.

## Remaining consistency decisions

- **Three-port layout:** Try a single row of three 68 px cells with 7 px gaps. MIDI SwitchBox 1-3 **Target** uses the installed scale-point labels `Port 1`, `Port 2`, and `Port 3`. Each cell remains a NAV stop.
- **Legacy chrome:** The nested dialog keeps its existing title color and Close reticule; the yellow parameter-name rule applies to the plugin window's subtitle, not the title bar. Clock Source below demonstrates the proposed alignment; existing enum and system menus still use the old check prefix in production.

![MIDI SwitchBox 1-3 in one row, with applied and focused states](three-port-grid.png)

## Keep the check in value-list popups

![Clock Source with left-aligned labels, a right-aligned check, and independent NAV focus](selection-popup.png)

For generic value pickers like Clock Source, propose the plugin menu's left-aligned rows with a fixed right-hand check for the applied value. The label doesn't move and the yellow reticule can surround a different row. Keep click-to-apply and auto-dismiss. This is a shared picker styling proposal, not a production change to Clock Source or today's enum drill-in.
