# Single-value plugin editor — design drafts for #310

**Recommendation:** Keep the #310 overview and its quick Tweak1 edits. Add a focused body when a player opens a parameter; keep the plugin title and **Back / Bypass / Reset** footer. A generic plugin with exactly one eligible parameter could open the same body directly. Don't decide which parameter is “special” from LV2 port order on a multi-control plugin: the first ZamDelay control is Invert, not Time.

## Player stories

Manual sources: `using/navigation.md` (deep edit, tap tempo, v2), `using/plugins.md` (pinned controls and numbered badges), `using/mod-ui.md` (MIDI ranges, persistence, snapshots, files), `plugins/digital-delay.md` (ZamDelay settings), and `src/_data/plugins.json` (installed collection and plugin descriptions).

| As a player, I want… | What I'd try on the pedal | Where it overlaps |
|---|---|---|
| To set a sound by ear but see the exact value when I look down. | Increase System Compressor Release, then sweep LowPassFilter Freq; hear each change without confirming it. | Same editing path as quick Tweak1 adjustments; only the presentation changes. |
| To land exactly on a repeatable stepped setting. | Set MDA Degrade to 8 bits, then switch LowPassFilter Order to 2. | Whole numbers and labeled choices both detent, but Order sends `1` when the screen says `2`. |
| To read a mode before changing what I hear. | Set System Compressor to Mild, or choose dotted eighth for Bollie Delay's left channel without touching the right. | A short set fits inline; long or numerous labels need a list. Don't imply equally spaced DSP values or link stereo controls. |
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

The largest enum among the eligible single-control plugins has **17 choices**: MIDI Monophonic Legato, MIDI Duplicate Blocker, and MIDI Note Toggle each offer **Any** plus **01–16**. The longest individual label in this group is **8 characters** (`Port 1-2` or `Port 3-4` on the MIDI SwitchBox 2C variants). Short labels alone don't mean a grid fits: the 17-choice enum needs scrolling.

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

Rendered with the real uilib Dialog, category scheme, fonts and shared footer over the manual's LCD backdrop. These are static interaction proposals, not a new production panel. Example ports, properties, and bounds checked against installed LV2 TTL on the pedal; display values are illustrative.

The inline images are the current proofs. Values use the existing **16 pt regular** parameter font; only the title and arc-style parameter labels retain their established bold weights. Center value text with the arc dial's fixed cap-height baseline (`uilib/arc_dial.py`), not the ink bounds of each string. Yellow marks NAV focus: use the existing yellow emphasis for a focused numeric editor or pill, and the yellow reticule for a focused choice or button.

### Numeric

![Linear, logarithmic and integer LCD drafts](ranges.png)

- **Linear / log:** Give the 220 px graph equal **18 px side margins** and align the endpoint labels to the field. Linear starts at 1, 2, 3 px; only log retains its existing 3 px minimum. The [8× coverage crop](proof-coverage.png) shows fractional tops with the original colors and 1 px stroke. Sides and bottom stay pixel-aligned. Below 1 px, the bar fades across its full width. Reuse the edit path's normalization and log fallback.
- **Integer:** Put the readout closer to the parameter name than to the ticks. QUANT and CHANNEL share a bottom baseline: **25.2 px selected** (14 × 1.8), **9.1 px unselected** (7 × 1.3). Use an exact readout without individual ticks when they won't fit. MDA Degrade Post Filter remains a reference for integral edits on a log curve.

### Choices

![Enum LCD drafts](choices.png)

- **Short sets:** use the action grid when every label is under 12 characters and the grid fits. Center rows with 7 px gaps and at least 8 px horizontal label padding. Size the cells for the widest **checked** label, not just the current one, so the grid doesn't reflow when committing a choice. Order fits three across; Comp Mode wraps to two plus one because `✔ Heavy` needs more room. Order displays 1/2/3, not raw 0/1/2.
- **One shared choice body:** use a centered, scrollable list for long labels, as shown with amsynth Filter Slope. Single-column list rows are 24 px tall with 3 px gaps; choice and action grids keep their 7 px gaps. Keep option construction, scale-point mapping, and selection common to both layouts.

### States and tempo

![Toggle and tempo LCD drafts](states.png)

- **Toggle:** Use an analytically drawn pill and an explicit regular-weight On/Off label. In the proof the pill is 2 px lower than the previous pass; the label is 4 px lower, adding 2 px of space beneath the pill. Use the actual endpoints. A two-choice enum retains its LV2 labels.
- **Tap tempo:** Bollie Delay has separate `tempo_host`, `tempo_user`, and `tap` ports and a mode that chooses among them. The designated host BPM port is already hidden; `tempo_user` is a normal numeric control. Neither is a single-control example. The installed single-control example is avocado: MOD-UI marks its Time port `tapTempo`, but its range is **10–250 ms**. Show milliseconds, not BPM. Metadata alone doesn't authorize a new NAV tap action or global transport binding.
- **Chrome:** no instructional subtitles. Use the production `small` font and standard vertical centering for Back / Bypass / Reset.

### Looper action grids

![Loopor and LoopJefe action grids](exceptions.png)

Use the shared grid with the existing action font and button shapes. Center each row, including the last partial row; wrap at a word boundary to preserve padding (Loopor's **Reset / loop**). Installed Loopor exposes Activate, Dub, Undo, Redo, and Reset as triggers, alongside Threshold and Dry Amount. LoopJefe's `advance` and `reset` are momentary actions; don't invent separate Record/Play/Dub ports. The `~/dev/loopjefe` checkout wasn't available, so the draft references this repo's `feat/loopjefe` integration branch. Classify triggers before toggles, and only fire on explicit activation. **Reset loop** is an action, distinct from the footer's parameter **Reset**.

## NAV focus is separate from the current value

- **Numeric editor or pill focused:** use the original yellow emphasis on the readout, active graph fill or tick, and On/Off pill and label. No additional reticule surrounds the numeric editor or pill.
- **Numeric editor or pill unfocused:** show the same value neutrally: white readout, light graph fill against a dim track, taller white tick, or white toggle knob and label. Yellow moves to the new target.
- **Choices and actions:** the enum check stays white, and the yellow reticule moves between choices, action buttons, and the footer. Active Bypass keeps its orange fill independently of focus. Momentary actions have no persistent check or highlight.

Reuse the old `uilib/menu.py` check prefix (`✔ `). Center the complete checked label on the same baseline as an unchecked one: the check sits immediately before the value and nudges the text, instead of occupying a leading gutter. The check follows the applied value, not the NAV reticule.

![NAV walks through both choices and all three footer buttons; a click moves the check](focus-traversal.png)

Each enum choice and action button is an individual NAV stop, in visual order (row-major for grids), followed by **Back → Bypass → Reset**. A turn moves focus without changing a choice or firing an action. Click to apply the focused choice or fire the focused action. The hosted single-control editor stays open after applying a choice. Keep the existing selection dispatch; don't intercept raw NAV.

## Share the editor body

Extract the `Parameterdialog` graph/readout and the existing discrete selection body as reusable content, not a second `Parameterdialog`. Each kind should have one path from `Parameter`/`EditContext` to its labels, glyphs, selection, and edit semantics. Reuse the existing step and commit paths; neither host owns another copy of the value. Don't introduce a second renderer registry.

- **Existing drill-in:** the host owns the title, Close/timeout, and any auto-dismiss after a choice.
- **Single-control plugin:** this is already the deepest view. The host keeps Back / Bypass / Reset and keeps the editor open for auditioning. Don't open a second dialog for the same value.

## Decisions before implementation

- **Entry:** Recommend overview → focused value for multi-control plugins; direct focus only when there is exactly one eligible editable value. An explicit per-plugin hero parameter could favor performance ergonomics, but the overview must still give access to other controls.
- **Reset:** Keep current plugin-wide scope if “same footer” means same actions; it restores the parse-time pedalboard values for unlocked parameters, excluding bypass. If focus should restore only the active value, make that difference explicit in the label rather than silently changing Reset.
- **Controls:** Focused numeric/choice editing needs a NAV-only path with a clear exit to the footer. On v3, show a Tweak badge only if that encoder really owns the current edit. Use the existing selection dispatch, edit steps and MOD-UI commit/reconcile path; don't give the new editor a private copy of plugin state. Define footer traversal and return focus before wiring it up.

## Addendum — decisions after the proofs (fold into the sections above)

The inline images above predate this addendum. Re-render and replace them while folding these decisions in; don't leave the earlier Choices or checkmark guidance standing.

1. **One detent line for integers and enums.** Delete the 2–3 button Choices layout, the grid/list split, and the "under 12 characters" rule. An integer gets one tick per step. An enum gets one tick per **declared scale point**, positioned by choice **index**, never by the raw LV2 value (dense channel enums happen to be consecutive, but don't rely on it).
2. **Tick line carries only the ends.** Under the line, print the first and last choices for an enum, or the numeric minimum and maximum for an integer. Do not print the current value under its tick. The value above the line already carries it (`8 bits`, `Light Comp`). Anchor the end labels to the field edges, left- and right-aligned inside the 18..238 px field, not centered on the end ticks; `Port 1-2` / `Port 3-4` would clip if centered.
3. **No checkmark.** Remove the `✔` prefix and the `uilib/menu.py` check-prefix guidance. The tall current tick marks the applied choice; focus color still separates focused from unfocused. The old menu prefix is prior art, not a requirement.
4. **Enum labels are selectors, not prose.** Every eligible single-control enum on the device is a channel or port selector: 3 × `Any, 01–16`, 1 × `01–16`, and 14 × port/switch selectors with 2–3 choices. The densest is 17 ticks across 220 px (~13.75 px spacing); still legible with 1 px ticks and a 3 px selected tick. Long prose enums (`Light/Mild/Heavy`, amsynth slope) exist only on multi-control plugins and are not in scope for the single-control entry.
5. **NAV stops shrink.** With a detent line, each enum choice is still an individual NAV stop — the tick under focus is the current value, and the above label updates as you turn. `focus-traversal.png` must therefore be re-proved against a detent line, not the old list rows; keep **choices → Back → Bypass → Reset** order and the rule that a turn does not apply, a click does.
6. **Multi-control drill-in stays as-is for now.** `_open_parameter_menu` still uses `draw_selection_menu`. Do **not** silently replace it in this change. The detent line is the single-control editor body; unifying the drill-in would delete a second enum renderer but changes auto-dismiss behavior, so treat it as a separate decision after the single-control path lands.
7. **Unfocused state.** For an enum, the selected tick and above label go white when focus leaves; end labels stay muted. The yellow reticule moves to the next stop. For integer/pill, keep the focus rules already stated above.
