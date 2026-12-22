# pi-Stomp

The hardware UI of a guitar pedal: Python on a Raspberry Pi that reads footswitches,
encoders, knobs and expression pedals, and paints a 320x240 LCD from a 10ms polling loop.
It controls the effects; it does not process the guitar signal.

Live edits go to mod-ui over WebSocket, or to mod-host as MIDI CC through JACK. Switching
boards or snapshots, and saving, go to mod-ui over REST. mod-ui drives mod-host, which runs
the LV2 plugins, and echoes state back to us.

| Neighbour | Role | Source |
|---|---|---|
| mod-ui | Web UI and pedalboard state; the authority we reconcile against | `TreeFallSound/mod-ui` |
| mod-host | Runs the plugins; applies MIDI-learned CCs | `TreeFallSound/mod-host` |
| jack2 | Audio and MIDI routing | `TreeFallSound/jack2` |
| pistomp-recovery | Updates and audio card choice; takes over if we crash-loop | `TreeFallSound/pistomp-recovery` |
| lcd-splash | Owns the LCD at boot, until we claim it | `pi-gen-pistomp/debpkgs` |
| pi-gen-pistomp | Builds the OS image; packages and publishes all of the above | `TreeFallSound/pi-gen-pistomp` |

We stop when mod-ui stops, and need JACK and mod-host to start. If the cause is in a
neighbour, say so instead of working around it here.

## Commands

```bash
uv run pytest                    # all tests
uv run pytest --snapshot-update  # accept changed LCD snapshots
uv run pyright                   # must be clean
uv run ruff check .              # must be clean
uv sync                          # ALWAYS run after touching uv.lock
./run_emulator.sh                # desktop UI; needs MOD Desktop running
./deploy.sh                      # push this working tree to pistomp.local and restart
```

**Deploy with `./deploy.sh`, not `scp`.** It skips dependencies, `setup/`, `debian/`,
YAML and JSON; `docs/deploying.md` says how to ship those.

## Read before you touch

| Touching | Read |
|---|---|
| Anything unfamiliar; where a subsystem lives | `docs/architecture.md` |
| A device: deploying, logs, LCD screenshots | `docs/deploying.md` |
| `debian/`, `build.sh`, dependencies, `CHANGELOG.md`, versions | `docs/releasing.md` |
| WebSocket, bypass, parameter commits, pedalboard or snapshot loads | `docs/mod-ui.md` |
| Controls, `declare_bindings()`, `common/contexts.py`, blend input | `pistomp/input/README.md` |
| `uilib/`, any `pygame.Surface`, widget painting | `uilib/README.md` |
| `plugins/` | `docs/plugin-panel-tutorial.md`, then `docs/plugin-customization-guide.md` |
| LV2 port symbols, TTL, `lv2plugins.tar.gz` | `docs/lv2-ttl-guide.md` |
| SPI speed, LCD push timing | `docs/spi_lcd_timing_pi3.md` (v2), `docs/spi_lcd_timing_pi5.md` (v3) |

Read the code before trusting any doc, excluding this one. Paths into `pi-gen-pistomp` and
`pistomp-manual` are separate repos, checked out beside the main checkout, not beside a
worktree.

## Agent behaviour

- **Stay consistent with the existing architecture.** Extend what's there before adding something new.
- **When the design space is ambiguous, ask; don't guess.** Unwinding a guess costs me far more than answering a question.
- **Start from the player's experience**, not the code's.

### Rules

- **pyright zero.** No new errors, ever.
- **No broad `# pyright: ignore`.** A blanket ignore is a bug you haven't found yet.
- **`getattr` / `hasattr` are banned.** If you reach for them, the type is wrong — lean on the annotations and `cast` where you must. A dynamic attribute is a typed protocol you haven't written yet.
- **Dependencies form a DAG.** No cycles between modules.
- **MOD-UI is the single writer** of bypass and parameter state. We emit, paint
  optimistically, and reconcile against its echo. Never treat local state as truth.
- **No comments explaining course corrections.**
- **Production python files must always have AGPL headers.** Copy the SPDX block from any of them, e.g. `pistomp/adcswitch.py`.
- **NAV is unhijackable.** Rotate/click/longpress on the NAV control always operates on
  the current selection. No panel or binding may consume a raw NAV event, and no
  `declare_bindings()` row may name `cls=NAV` — it's the one axiom the precedence
  resolver doesn't apply to. Enforced by the base `Panel`, not convention.
- **Immutable at domain boundaries.** Data that crosses from config to application is a frozen dataclass. Do not mutate it.
- **Lifecycle symmetry.** The code that creates an association must close it. Do not depend on a downstream sweep to clean up.
- **Domain separation.** Config (`pistomp/config/`), hardware, and application are three separate domains. Hardware objects must not cache config state. Config types must not reference hardware objects.
- **No new blocking calls (nmcli, systemctl, HTTP) on the UI thread.** They stall
  the polling loop. Use a worker thread and poll-drain the result.

### Writing code here

Match the file you're editing — its naming, its purpose, its comment density, docstrings or no (ask: is this an API or something internal)?

**Comments are short clauses, and rare.** Write one only to state a constraint the code
cannot show: a hardware quirk, a protocol asymmetry, a why-not-the-obvious-thing. Never
narrate what the next line does, never justify your change to the reviewer, never leave
observability cruft. If a comment explains *what*, delete it and fix the name instead.

```python
# good — states a constraint you cannot read off the code
# ADC noise never reaches the rails; clamp or the pedal loses its endpoints.

# bad — narrates, justifies, or restates
# Now we clamp the endpoints. This is important because we want the expression
# pedal to be able to reach its full range, which it otherwise would not due to
# noise in the ADC readings, so we force values near the extremes to snap.
```

Same for prose: answer the question, skip the preamble.

## Tests

The `snapshot` fixture asserts the rendered LCD matches a baseline PNG. `snapshot()`
auto-numbers; `snapshot("label")` names; reusing a name asserts the screen returned to
that state.

On a snapshot mismatch: **fix real failures first.** When only snapshot differences remain, run `--snapshot-update` to populate the working copy, then show me the changed files as soon as they regenerate and what you expect them to look like. You can lean on me to tell you if anything's wrong.

A user-visible change adds its bullet under `## [Unreleased]` in `CHANGELOG.md`.

## Pull requests

Under 250 words. Focus on motivation; don't restate the code.

- `## Why`: the problem as the player or developer meets it, and why this approach.
- `## Reviewers`: what to try on a pedal, what was and wasn't tested, and any risk the diff doesn't show.
- Screenshots for any UI change.
