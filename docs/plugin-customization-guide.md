# Plugin Customization Guide

Architecture reference for `plugins/`. For step-by-step instructions on adding a new plugin's UI, see `plugin-panel-tutorial.md`.

## Conceptual Dimensions

Every plugin customization is a point in a small space:

| Dimension | What it controls | Values |
|---|---|---|
| **Presentation** | Fullscreen vs compact card vs cosmetic-only | `FullscreenPluginPanel`, `PluginWindow`, or neither |
| **Visualization** | How the plugin's state is drawn | Curve (parametric EQ), bars (graphic EQ), transfer graph + parameter rows (compressors), pinned arc rings (`ParameterWindow`), custom (Notes, NAM) |
| **Encoder routing** | Which tweak encoder does what | Per-panel-family convention, see below |
| **Tile chrome** | How the tile looks in the main grid | `category`, `tile_active_color`, `tile_border`, `display_name_fn`, `subtitle_fn` |
| **Extra data** | Per-instance state from `effect-N/` TTL | `extra_data_fn` → `PluginExtraData` subclass |
| **Live controls** | Names, ranges and choices that change with the loaded file | `patch_data_fn` → `PortDescriptions` |

A plugin can combine a panel with custom tile chrome (most EQs/compressors), or have only tile chrome with the real UI living elsewhere (NAM — panel opens from the system menu, not a tile long-press).

---

## Registry & Dispatch

`plugins/customization.py` holds `dict[URI, PluginCustomization]`. Each `plugins/{name}/__init__.py` registers at import time, and every module is imported once from `plugins/__init__.py` to trigger registration — a plugin missing from that import list is invisible to `lookup()`.

```python
register(
    "urn:distrho:a-comp",
    customization=PluginCustomization(panel_cls=AcompPanel, display_name="DISTRHO Compressor"),
)
```

The URI must match `manifest.ttl` and the pedalboard TTL's `lv2:prototype` exactly — no normalization.

`lcd320x240.plugin_event()` on long-press:

1. `panel_cls` set → `handler.show_fullscreen_panel(plugin, panel_cls)`
2. Else → `ParameterWindow` (pinned arc rings + scrollable list)

`panel_cls` covers both fullscreen and windowed presentations — `PluginPanel` subclasses share one constructor signature `(*, plugin, handler, on_dismiss)`, so dispatch doesn't need to know which. `intercept_shortpress=True` (Notes) also opens the panel on short-press instead of toggling bypass.

### `PluginCustomization` (`modalapi/plugin_customization.py`)

```python
@dataclass(frozen=True)
class PluginCustomization:
    panel_cls: type[PluginPanel] | None = None
    display_name: str | None = None
    display_name_fn: Callable[[Plugin], str | None] | None = None
    subtitle_fn: Callable[[Plugin], str | None] | None = None
    intercept_shortpress: bool = False
    category: str | None = None                        # replaces mod-ui's category (colors, tint, LEDs)
    tile_active_color: tuple[int, int, int] | None = None
    tile_border: RectBorder | None = None
    extra_data: PluginExtraData | None = None
    pinned_params: tuple[PinnedParam, ...] | None = None  # arc rings; None = heuristic
    hidden_params: frozenset[Symbol] = frozenset()     # ports no UI may paint
    control_label_fn: Callable[[Parameter], str] | None = None  # live label for a bound control
```

---

## Panel Class Hierarchy

```
PluginPanel[TState]            plugins/base.py — geometry-agnostic core
├── FullscreenPluginPanel      plugins/fullscreen.py — whole 320×240 LCD
│   ├── ParametricEqPanel      plugins/eq/parametric.py
│   ├── GraphicEqPanel         plugins/eq/graphic.py
│   ├── CompressorPanel        plugins/compressor_base.py
│   └── NotesPanel, TapReverbPanel, Fil4Panel, ... (one-off panels)
└── PluginWindow                plugins/window.py — centered rounded card
    └── ParameterWindow         plugins/parameter_window.py — arc rings + list
```

`ParameterWindow` is the default: any plugin with no `panel_cls` gets it on long-press. It is not subclassed — what it renders is *declared* via `pinned_params` (below).

`PluginPanel` owns the plugin/handler refs, param-send coalescing queue, and Back/Bypass/Reset actions, but commits to no geometry. `FullscreenPluginPanel` and `PluginWindow` each initialise a different `uilib` panel base (a plain opaque `Panel` vs `RoundedPanel`) and share the same bottom button row via `plugins/chrome.py`'s `build_bottom_row()`.

### Subclass Contract

```python
class MyPanel(FullscreenPluginPanel[MyState]):  # or PluginWindow[MyState]

    def snapshot_state(self) -> MyState:
        """Read plugin.parameters into a typed state object."""

    def apply_state(self, state: MyState) -> None:
        """Push state back into the panel's widgets."""

    def build_widgets(self) -> None:
        """Create widgets; self.add_sel_widget(...) for Nav cycling.
        The base appends Back/Bypass/Reset chrome after this returns."""
```

- **Bypass**: toggles `plugin.set_bypass()`, sends WS, refreshes style.
- **Reset**: restores all non-bypass, non-locked symbols from `plugin.pedalboard_snapshot`.
- **Param-send coalescing**: `set_param(symbol, value)` queues a change; `tick()` drains it — rapid encoder spins collapse into one send per symbol. A subclass `tick()` override must call `super().tick()`.
- **Encoders**: override `declare_bindings()`. The base `on_event` resolves the rows and fires the winner; see `pistomp/input/README.md`.

### `PluginWindow` specifics

Compact card, `WIN_W`/`WIN_H` class attrs (default 304×208), title band + same chrome row, `content_box` for subclass widgets. Registered via `handler.show_fullscreen_panel` like a fullscreen panel — it participates in the same board-change bookkeeping.

### `ParameterWindow` — arc rings + scrollable list (the default)

Every plugin without a `panel_cls` gets this on long-press. Pinned params render as arc rings up top, the rest as a scrollable text list; height grows with row count (1-4 rings → 1 row, 5-8 → 2 rows). It handles layout, badges, Tweak1 editing of the selected ring, and LONG_CLICK reset to snapshot.

Each writable `atom:Path` parameter with `mod:fileTypes` also gets a file row, which opens `FilePickerPanel` (`plugins/file_picker.py`). Nothing is registered on our side: a plugin opts in through its TTL. The declared types go to mod-ui's `GET /files/list?types=…` untouched, the same request its web UI makes, so mod-ui alone decides which folders and extensions fit. To support a new type, add it to mod-ui's `FilesList`, not here. Tweak1 loads where the knob rests, both in the picker and on the row. If a plugin ignores a file sent while it is still loading another, register it with `drops_overlapping_loads=True` and `modalapi/file_loads.py` holds the newest request until the plugin reports back.

**There is no subclass.** Declare the rings on the registration:

```python
register(
    "urn:my-plugin-uri",
    customization=PluginCustomization(
        display_name="My Plugin",
        pinned_params=(
            PinnedParam(Symbol("drive"), "Drive"),
            PinnedParam(Symbol("freq"), "Freq", display_fn=fmt_hz),
        ),
    ),
)
```

`PinnedParam(symbol, label, display_fn=None)`. Colour is derived from the param's unit at render time, not declared. Declare no `pinned_params` and a heuristic pins the first few continuous params.

### Controls that change with the loaded file

LV2 fixes a port's name, range and choices. A plugin whose file decides them can publish them in a writable property, and `patch_data_fn` turns that into a `PortDescriptions`: a `PortInfo` overlay per port, or `None` for a port the file has no control for. See `plugins/nam/parametric.py`.

Only the presentation changes. The value stays in the port's own range, so MIDI, snapshots and mod-ui are unaffected; `displayRanges` sets the numbers a player reads. `ParameterWindow` hides unused rows and resizes, an open editor closes if its control changed, and controllers bound to an unused port do nothing. Fullscreen panels do not follow descriptions.

### Hiding redundant ports

`Plugin.visible_parameters` is what the UI paints; `plugin.parameters` remains the full state. Two filters compose:

- **`common.parameter.is_hidden_port`** — automatic, from the port's own LV2 metadata: `notOnGUI`, or one of `HIDDEN_DESIGNATIONS` (`enabled`, `freeWheeling`, the `time#` transport ports). This is the same rule mod-ui applies to its own GUI, where the list is literally named `badports`. The designated `enabled` port matters most: mod-host writes the *inverse of the bypass value* into it, so it **is** `:bypass`, and painting it would give the user a knob that desyncs bypass.
- **`PluginCustomization.hidden_params`** — curated per-URI, in `plugins/redundant_ports.py`, for the Calf/Invada plugins that roll their own `bypass`/`on`/`power` port and declare no metadata to catch it by.

`register()` and `hide_params()` both merge `hidden_params`, so a panel and a curated hide list for the same URI coexist regardless of import order.

Hidden is a *display* exclusion. MIDI bindings, `pedalboard_snapshot`/Reset and `param_set` echo reconciliation all still see the parameter.

### `CompressorPanel` — shared compressor family (`plugins/compressor_base.py`)

Fullscreen: a readout strip across the top (shared `ReadoutBar`, `plugins/layouts/readout_bar.py`, also used by the mixer), a square transfer graph on the left, a scrolling parameter-row list on the right, and a pinned GR readout below the rows. The graph draws the plugin's transfer curve plus handles, a 1:1+makeup guide, a threshold guide, a knee bracket, and the live gain-reduction dot/segment; `GrMeterClient` feeds it from JACK ports `effect_{n}:{in,out}_audio_sym`. A concrete panel supplies only a `SPEC`:

```python
from common.parameter import Symbol
from plugins.compressor_base import CompressorPanel
from plugins.layouts.compressor_laws import DecibelKneeLaw
from plugins.layouts.compressor_spec import CompressorSpec

class AcompPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=Symbol("thr"),
        rat_sym=Symbol("rat"),
        mak_sym=Symbol("mak"),
        kn_sym=Symbol("kn"),
        att_sym=Symbol("att"),
        rel_sym=Symbol("rel"),
        law=DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), Symbol("kn")),
        extras=(Symbol("sidech"),),
        formatters=(...),
    )
```

`CompressorSpec(thr_sym, rat_sym, mak_sym, kn_sym, att_sym, rel_sym, law, ...)` — `kn_sym=None` drops the Knee row for plugins without one; `in_audio_sym`, `out_audio_sym`, `extras`, `labels`, and `formatters` adapt per-plugin ports and display units. The law owns the transfer curve (including Calf/CAPS/MDA non-dB ports and inverted rotations), so the graph, dot inversion, and row formatting all read the same domain values. Parameters beyond the six core rows are appended as extras in the scrolling list. Row and readout badges come from the resolved binding table, never hard-coded. Encoder routing: Tweak1 edits the Nav-selected row, Tweak2 is always Threshold, and Tweak3/Volume is always Ratio (the explicit `override_volume=True` declaration).

Used by: `acomp`, `advanced_compressor`, `calf_monocompressor`, `caps_compress`, `invadacompressor`, `mda_dynamics`, `zamcomp`.

### Encoder Convention by Family

| Encoder | Parametric/Graphic EQ | Compressor | ParameterWindow | Notes |
|---|---|---|---|---|
| Tweak1 (id=1) | Gain (parametric) | Nav-selected row | Selected ring | — |
| Tweak2 (id=2) | Frequency | Threshold | — | — |
| Tweak3 (id=3) | Q | Ratio | — | — |
| Nav | Band select | Row select | Ring select | Compressor extras scroll |

---

## The Glyph Ecosystem

All glyphs live in `uilib/glyphs/`, render to SRCALPHA pygame surfaces, and are blitted by widgets. Most are **alpha masks** (white RGB, coverage in alpha) tinted at blit time via `BLEND_RGBA_MULT`; a few bake color into `render()`.

| Glyph | File | What it draws | Used by |
|---|---|---|---|
| `ArcRingGlyph` | `arc_ring.py` | 300° arc ring from 7-o'clock, split at value t | `ParameterWindow` pinned rings, NAM knob widget |
| `CircleGlyph` | `circle.py` | Filled circle, AA edges | Parametric EQ band nodes, footswitch dots |
| `RingGlyph` | `circle.py` | Centered-stroke ring (hollow circle) | Parametric EQ selection halo |
| `KnobGlyph` | `knob.py` | Hollow ring + pointer line (potentiometer) | Analog control strip icons |
| `ExpressionPedalGlyph` | `expression_pedal.py` | Rocker pedal silhouette | Expression pedal icons |
| `PillGlyph` | `pill.py` | Rounded-rect badge with label | Status badges |
| `RoundedRectGlyph` | `rounded_rect.py` | Filled rounded rect, per-side border | Plugin tiles, buttons |
| `SignalBarsGlyph` | `signal_bars.py` | Cellphone-style signal bars | WiFi status |
| `EthernetCableGlyph` | `ethernet_cable.py` | RJ45 plug silhouette | Ethernet status |

Most glyphs cache their surface factory with `@lru_cache` so repeated renders with the same parameters share one surface.

---

## The Two EQ Panel Families

**Parametric** (`plugins/eq/parametric.py`, `ParametricEqPanel`): frequency- response curve across 320px with selectable band nodes. `BandSpec(name, kind, enable_sym, freq_sym, q_sym, gain_sym, shelf_side, freq_min, freq_max, q_min, q_max, color, gain_min=-18.0, gain_max=18.0)`, `kind` ∈ `peak|shelf|hp|lp`. CLICK toggles band enable, LONG_CLICK resets.

**Graphic** (`plugins/eq/graphic.py`, `GraphicEqPanel`): vertical bars, 10 visible at a time, scrollable. `GraphicBandSpec(name, freq_hz, gain_sym, color, gain_min=-18.0, gain_max=18.0)`.

Both: a concrete panel just overrides `build_band_specs()`; the base handles rendering, encoder routing, and state.

---

## Special Cases

- **NAM** (`pistomp/nam/panel.py`) — a bare `Panel`, not a `PluginPanel`: it manages a capture session, not plugin parameters. `plugins/nam/__init__.py` registers cosmetic-only customization (tile color/border, and a name taken from the loaded model); the panel opens from the system menu. Choosing a model uses the generic file row.
- **Notes** (`plugins/notes/panel.py`) — `FullscreenPluginPanel[None]`, no editable state. Reads text via `extra_data_fn` from the `effect-N/` TTL and displays it as a scrollable viewer. `intercept_shortpress=True` so a single click opens the panel instead of toggling bypass.

---

## UI Constraints

| Constraint | Value |
|---|---|
| Display | 320 × 240 pixels, 16-bit RGB |
| SPI clock requested | 50 MHz (v3), 66.7 MHz (v2) |
| LCD poll | Every 20ms |
| Fonts | `uilib/config.py`, overridden by `ui/config.json` |
| Chrome row | y=210-240, three buttons (`MIN_CHROME_WIDTH`=210 for windows) |
| Nav cycle | Widgets in `add_sel_widget()` order |
| Tweak encoders | 3 (v3) or 1 (v2), id 1/2/3 |
| Surface format | Never bare `pygame.Surface((w,h))`; see `uilib/README.md` |

---

## What is already customized

`plugins/__init__.py` lists every registration module; `plugins/pinned_params.py` holds the panel-less ones. From the repo root:

```bash
uv run python -c "import plugins; print(*sorted(plugins.registered_uris()), sep='\n')"
```

A URI registered only by `plugins/redundant_ports.py` hides ports and has no custom UI.
