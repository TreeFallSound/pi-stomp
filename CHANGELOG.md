# Changelog
Notable user visible changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/en/1.0.0/)
and this project adheres to [Semantic Versioning](http://semver.org/spec/v2.0.0.html).

## [Unreleased]
### Added
- A global parametric EQ in the Audio & MIDI menu: eight bands and an output Gain over everything the pedalboard plays, on every sound card. Click the Equalizer row to shape it, or long-press the row to switch it on or off. Save keeps your settings across boards and restarts. The metronome, Ethernet audio and recordings are not equalized.
- Start and stop the transport from the Audio & MIDI menu.
- An asterisk beside the Wi-Fi icon shows unsaved edits: orange when the pedalboard differs from its saved file, cyan when the knob values also differ from the current snapshot. Select it to Save or Revert. It needs a MOD-UI that reports edits; an older one shows nothing.
- Compressor panels now include Attack and Release plus plugin-specific controls such as Mix, Limiter, Gate, Slew, Sidechain, RMS and Stereo Link. The panel shows a live gain-reduction dot and bar on the transfer graph and a pinned GR readout with peak hold.
- Calf Compressor (stereo), CAPS CompressX2 and Invada stereo compressor now have their own panels, with the correct left/right audio ports and stereo-specific controls.
- Pick a plugin's files from the pedal: NAM models, cabinet and reverb IRs, soundfonts and audio files. Long-press the plugin, then click its file row to browse the same files and folders the web UI offers. Tweak1 auditions as you turn, there or right on the file row. Tweak2 jumps between folders, as does clicking the folder name at the top; long-press a row to get there. Apply keeps the file you hear; Cancel puts back the one you had. Reset in the plugin's window restores the file the board was saved with.
- x42-eq, DISTRHO, ZamEQ2, Calf 5-band and rkr Parametric EQ panels have an output Gain step after the last band. It is the line across the graph, and moves the whole curve with it: Tweak1 turns it, or click it for its dialog. Turn it down if a boost clips.
- An encoder that picks patches on an external MIDI device can show their names. Put a REAPER `.reabank` file in `~/data/patch-names/` and set `patch_name` on the encoder: turning it opens a list of patches, and each click loads the highlighted one.
- `midi_range` limits an external-MIDI encoder to part of the device's range, e.g. `[0, 28]`. Set it in a pedalboard's `config.yml` to offer only the patches that suit that board.
- With no expression pedal configured, a continuous parameter MIDI-learned to CC 11 (e.g. from a Bluetooth EV-1-WL) now shows as the expression pedal in the first control slot, with a live value bar.
- Session recording can be toggled by giving a footswitch `longpress: toggle_recording` (opt-in). Its LED blinks while recording; a short press still runs the switch's normal action. Switching to a pedalboard that removes that footswitch stops the recording.
- Hold Reset in an EQ panel to flatten it: every gain goes to 0 dB, and x42-eq's high-pass and low-pass switch off. Frequencies and widths stay. A click still resets to the pedalboard.

### Changed
- Colours look more alike on v2 and v3 screens. Mid-tones are darker than before on v2.
- Text is smoother and its letters are evenly spaced. Dials, handles and rounded corners are smoother too.
- Letters have smoother edges, and screens with new text draw faster.
- Plugin names sit in the middle of their tiles. Many were 1 pixel too far right.
- EQ and compressor curves are smoother and even in weight, line up with the grid and handles, and follow a turning knob more closely.
- The global EQ replaces the IQaudIO Codec's own five-band EQ, which is switched off once when you update. The new EQ starts flat and off, so if you used the old one your pedal will sound different, and may be louder.
- The click's volume has its own row in the Audio & MIDI menu, Click Level: click it, or turn Tweak1, whether or not the metronome is on. Long-pressing Metronome no longer resets it.
- Turning the metronome on also starts the transport, if it is stopped and the clock source is Internal.
- Menu headers reserve room for letters like g and y, and leave more space between the title and its control badge.
- Ethernet Audio Interface shows the state of the link to your Mac: wired ports, dropouts, and a warning when something is wrong. Enable and Disable are gone; start and stop audio from the Companion on the Mac.
- Compressor panels are redesigned around a transfer graph, scrollable parameter rows and a pinned GR readout, replacing the arc dial column and target reticule. The graph and values use each plugin's real units (Calf linear gain, CAPS strength, MDA signed ratios).
- Tweak1 edits the selected row, Tweak2 is Threshold, and Tweak3/Volume is Ratio; encoder badges follow the resolved bindings.
- On v2 hardware, editing a parameter no longer redraws the compressor or parametric EQ graph behind the dialog; edits and metering catch up when the panel returns to the top. v3 keeps the full visualization live.
- Parameter dialogs right-align a value that would overflow instead of clipping it; compressor dialogs show plugin-specific formatting and honor inverted controls.
- Messages and prompts share one compact dialog.
- About lists each fact on its own row and has room for the long versions of unstable builds.
- Choosing another pedalboard from the menu while it has unsaved edits asks to go Back, Save or Discard. Choosing another snapshot asks only when that snapshot's knob values were changed. A footswitch never asks: it switches at once.
- The input LEDs now follow every peak of the audio, so they no longer miss hard pick attacks. Red means the input clipped, and stays on for half a second; yellow means it came within 6 dB of clipping. Green now shows quieter playing, down to -40 dB instead of -34.
- Generic plugin menus keep choice parameters in the list and reserve arc dials for continuous controls and switches, with selected exceptions such as the compressor mode.
- Several plugin menus have more useful pinned controls, shorter labels and clearer value readouts.
- Valve's Character dial label fits in full; Musical Delay pins L/R Cross and Damping as dials.
- VU Calibration is gone, along with the Adjust VU button in Audio & MIDI: the input LEDs no longer need it.
- The tuner, metronome and compressor meter leave more of the Pi for your pedalboard, which matters most on a v2. On a Pi 3A+ the tuner uses 5% of a CPU core instead of 23%, and each takes less than 1 point of DSP load instead of up to 4.
- The metronome costs nothing while it is off. It used to stay in the audio graph and hold 20 MB of memory. It now runs only while the click is on.
- The tuner hears your guitar almost at once. On a Pi 3A+ it used to take over 3 seconds.
- Compressor rows abbreviate long enum labels, use adaptive millisecond precision and show `OFF` at the MDA gate threshold.
- Back, Bypass and Reset stay visible at the bottom of plugin parameter windows while the dials and parameter rows scroll.
- Turning a knob in a plugin's window is several times quicker to show on a Pi 3: only what moved is redrawn.
- Bypassing or resetting a plugin from its window, or changing snapshot while the window is open, updates the window in one go, about 40% sooner on a Pi 3.
- Moving the selection a long way, such as wrapping from the first item to the last, is about a third quicker on a Pi 3: what lies between is no longer redrawn.
- Neural Amp Modeler plugins are a category of their own, "NAM", in the NAM yellow. Their dialogs and LEDs use it instead of the Simulator brown.
- NAM Capture has a new screen: choose how hard Out2 drives your pedal, and Set levels finds the In2 gain for you.
- NAM Capture takes your board off both outputs while it is open, so a high-gain pedal no longer whines. Changing boards closes it.
- NAM Capture shows a still screen while it records, because redrawing the LCD adds noise to the capture. Mute is gone: leave Out1 unplugged to capture in silence.
- NAM Capture stops if the audio drops out during a take, instead of saving a damaged file.
- Cancelling a NAM capture stops at once and no longer leaves a partial file in Audio Recordings.
- Listen, in NAM Capture, plays your guitar on In1 through the pedal, so you can hear whether the pedal itself is distorting.

### Fixed
- Restarting pi-Stomp unmutes the output, so a crash can't leave the pedal silent.
- The DISTRHO, ZamEQ2 and Calf 5-band EQ curves now take the plugin's output gain into account.
- An encoder routed to an external MIDI device keeps its position when you learn or clear a MIDI mapping in the web UI. Before, it jumped back to its starting value.
- Dialogs and menus no longer show a stray pixel outside their top corners.
- Long messages, such as Wi-Fi errors and NAM Capture's missing-file message, are no longer cut off.
- Saving a pedalboard from the LCD no longer undoes a rename made in the browser.
- Saving a pedalboard from the LCD keeps the current snapshot's edits. This needs MOD-UI 3.1-1 or later.
- A dialog's corners no longer turn jagged as you use it.
- Tweak1, 2 and 3 keep their jobs in a plugin window or the Audio & MIDI menu while one of its value dialogs is open. Before, they moved whatever they control on the pedalboard.
- pi-Stomp no longer sometimes crashes into Recovery with "GPIO busy" as it starts. The boot splash was still using the screen.
- A control added by a plugin update, such as Neural Amp Modeler's Quality, now shows on boards saved before the update.
- Unplugging a USB MIDI device while pi-Stomp looks for one no longer causes an error.
- Opening Recovery no longer blanks the screen while pi-Stomp closes.
- pi-Stomp no longer holds the audio card open through SDL's mixer, so JACK can open the HAT while pi-Stomp is running.
- Turning a dial back no longer leaves a stray dot at its right edge.
- The tuner reads high, bright notes more accurately. Some around C6 could be over 20 cents off.
- A plugin window with one row of dials and three parameter rows no longer scrolls by a sliver, and tall windows and menus sit better centred on the screen.
- The input LEDs no longer stay green in silence when Input Gain is near its maximum.
- NAM Capture no longer stops while its input is clean, or when the input it is not recording is loud. It stops when input 2 clips, however briefly.
- MDA Dynamics now shows signed ratios below Limit, and its transfer curve matches the plugin.
- With an updated MOD-UI, the compressor panel's gain-reduction meter now works on boards saved with older versions, and on plugins you've just added.
- Turning a knob mapped to a list parameter, such as a reverb type, moves the highlight and the check mark in its menu. Before, the sound changed but the menu didn't. The menu also opens on the current value.
- Closing NAM Capture no longer changes an Input Gain or Output Volume of exactly 0 dB to -10 dB.
- The setup hotspot keeps its SSID and password across reboots. pi-Stomp delegates hotspot control to the `pistomp-wifi` package, and `~/extras/hotspot.sh` changes the credentials.
- Turning a MIDI-bound encoder quickly no longer loses movement to late MIDI feedback. An older echo no longer rewinds the parameter or hides a different MOD-UI edit that arrives in the same update batch.
- pi-Stomp stops faster, most noticeably on a Pi 3A+ that has been on for a while.

## [v3.4.2] - 2026-12-18
### Changed
- The System menu is a grid of tiles: Tuner, Banks, Boards, Backup, the audio card, Capture (NAM Capture), Recovery and About, over Reboot · Shut down · Close. It opens on Close; one detent back is Shut down, one forward is Tuner. Backup dims with no USB stick, and says so when opened. When updates are waiting, Recovery shows the updates icon in blue, and its label alternates between Recovery and Updates while it is selected. Recovery is absent when pistomp-recovery is not installed.
- Boards holds Save, Reload and Update sample pedalboards; Backup holds Backup and Restore. System info is now About.
- The audio card tile opens Audio Interface, which shows the card and has Restart sound.

### Fixed
- Restarting the sound engine within a second or so of pi-Stomp starting no longer drops into Recovery. pi-Stomp ignored the stop request while it started up, so systemd killed it after 5 s and counted it a failure.
- On a Pi 5, first boot now sets the bootloader to power off fully on halt (`POWER_OFF_ON_HALT=1`). The script that does it was not executable, so first boot skipped it and a halted pi-Stomp stayed in standby.
- The metronome no longer crashes with `free(): invalid pointer` when pi-Stomp stops while the click is on.

## [v3.4.1] - 2026-12-16
### Changed
- The boot splash keeps animating while pi-Stomp loads, instead of freezing on "Loading pedalboard". pi-Stomp now takes the LCD while the splash is still running, and waits for any frame in progress to finish.
- The Wi-Fi menu is now "Wi-Fi & Bluetooth", in the menu title and in the toolbar label.
- Loading a board with blend snapshots no longer jumps to its first blend snapshot. The board opens on the snapshot it was saved with.

## [v3.4.0] - 2026-12-13
### Added
- Metronome: a click that follows the transport's tempo and time signature, with the downbeat accented. It runs in its own JACK client and sums directly onto the playback outputs, so the master volume does not change its level; mute does. Toggle it on the Metronome row in the Audio & MIDI menu; while it is on, Tweak1 trims its level (long-press resets it) and the level persists across reboots. The Audio & MIDI toolbar tile shows a metronome icon while the click is enabled and the transport is rolling.
- Bluetooth menu, inside the Wi-Fi menu (now "Wi-Fi & Devices"): turn Bluetooth on or off, pair, connect and forget BLE-MIDI controllers and HID devices on the LCD. It needs the `pistomp-bluetooth` package; without it the menu says so and offers nothing. Bluetooth accepts incoming pairing requests only while the nearby-devices list is open.
- Known Bluetooth devices reconnect on their own after a reboot: pi-Stomp registers its pairing agent, then powers the radio and connects them, with one retry for a controller that starts advertising a moment later. A controller that only connects while in pairing mode (the Roland EV-1-WL) still needs its Bluetooth button pressed when the unit was idle.

### Changed
- ALSA state seeding moved to firstboot/recovery (pistomp-audio `seed.sh`). `change-audio-card.sh` forwards to it.
- VU calibration moved from its own row in the Audio & MIDI menu to an "Adjust VU" footer button, taking the place of Restart.

### Fixed
- Long titles scrolled slightly past their last pixel before bouncing back; the scroll window now matches the drawn text area exactly

## [v3.3.2] - 2026-09-08
### Changed
- Removed the tap tempo REST fallback, as we now expect the websocket bridge to always be available.
### Fixed
- The parameter dialog on the LCD sometimes did not change values due to a race condition with respect to MOD-UI's `last.json`. pi-Stomp then did not send parameter changes to MOD-UI until you selected a different pedalboard. Parameters on a knob or an encoder continued to work, because they send MIDI CC.
- The LCD showed a bypass that MOD-UI did not receive, if you tapped it while a pedalboard loaded. The LCD now keeps the last value that MOD-UI confirmed.
- A parameter change from a plugin menu could be lost if the connection to MOD-UI was busy. pi-Stomp now sends the value again on the next cycle.
- The bypass button in a plugin menu did not agree with the footswitch LED, if the plugin had a footswitch. Every bypass is now one action, and the LED follows it.
- Turning an encoder or expression pedal bound to a parameter while a pedalboard loads no longer leaves the LCD on a value the audio never took: MIDI-CC sends are held back during the load, the same way parameter sends over the WebSocket already were, and the edit reverts on screen.
- An edit that MOD-UI cannot take — the connection is down, or a pedalboard load is in progress — now reverts on the LCD immediately instead of being shown as applied and retried later. A retry of an edit made during a load could deliver the old value after the switch, onto the newly loaded pedalboard.
- An expression pedal or knob bound to a parameter now moves the parameter the way a bound encoder does: the value is confirmed only when the send leaves, and the LCD bar shows the parameter's value instead of the raw pedal position, which could disagree with the audio on a logarithmic or stepped parameter.
- Turning a knob quickly no longer repaints the LCD once per echoed value: the parameter echoes of one poll cycle collapse to the last value per parameter, so a fast tweak paints once.

## [v3.3.1] - 2026-09-01
### Added
- "Please wait" dialogs while the unit shuts down, reboots, or restarts the sound engine, so the screen no longer looks frozen
- Screen capture for documentation and bug reports: `util/record_lcd.py --still` writes a PNG of what is on the LCD

### Changed
- Pedalboard/snapshot titles now auto-scroll only while selected with the NAV encoder. LCD updates over SPI are audible on the DAC at high gain, so this prevents noise while you play
- The NAV encoder can no longer be bound to a parameter or a MIDI CC, in config or by MIDI-learn: it always drives the current selection
- A malformed `default_config.yml` now stops startup instead of being reported in the log and used anyway
- A malformed pedalboard `config.yml` is now ignored: that pedalboard runs on the global defaults instead of a partly applied overlay

### Fixed
- Audio card mixer settings were not restored on the first boot after an install: the per-card fallback state files (IQaudIO, HiFiBerry, AudioInjector) were missing from the v3.3.0 package
- External MIDI messages from a pedalboard stayed active after you switched to a pedalboard that defines none
- Unlearning a footswitch's MIDI mapping in MOD-UI left the switch dead and lit: it kept no press action at all, and its keycap stayed at the plugin's last reported value
- Longpress on a knob in the Audio & MIDI menu crashed instead of resetting the knob to its default
- Backup and Restore crashed on a read-only USB drive; those menu rows are now greyed out, and Restore appears as soon as you plug in a writable drive
- Restore no longer reads `last.json` while it unpacks the backup over it
- Pedalboards list no longer shows deleted pedalboards after they are removed from MOD-UI
- Fixed a race condition where Restore would re-write `last.json`, triggering a crash when the pedalboard it refers to does not yet exist when it is re-scanned
- Long titles scrolled slightly past their last pixel before bouncing back; the scroll window now matches the drawn text area exactly
- Long titles kept scrolling (and driving the LCD) while a menu or dialog covered the main screen
- Global EQ in the Audio & MIDI menu no longer disappears on sound cards without the DAC EQ (and at unsupported sample rates): the Equalizer row and bars stay visible, perma-disabled with an [N/A] badge

## [v3.3.0] - 2026-08-14
### Added
- Welcome screen on startup
- Custom UI for MOD Mixer plugins (mono + stereo)
- Custom UI for CALF 5-band EQ
- Redesigned Audio & MIDI settings menu with graphical EQ
- New longpress actions for footswitches: emit MIDI CC, select snapshot, pedalboard up/down
- v2 hardware: correct SPI clock detection for Pi 3 (no longer assumes Pi 4/5)
- v2 hardware: parameter editing now uses the same quantized step grid as v3
- WiFi: optimistic menu — acts on selection immediately
- Transport (tempo) parameters can be bound to controls, with high-precision BPM over WebSocket

### Changed
- System IP addresses now shown in System Info
- For external MIDI, `midi_port` now requires `midi_channel` as well
- Parameter menus redesigned with EQ badges, arc rings, and selection reticules (yellow highlights)
- WiFi: fix stale scan results in network list
- WiFi: simplified internals
- v2 hardware: skip aggressive LCD reset (no longer needed)
- Performance: faster pedalboard rendering (cached glyphs/tints, fewer repaints)
- Performance: WebSocket reconnects immediately on close instead of polling
- Performance: startup no longer stalls on dpkg version check
- Performance: MIDI/control updates coalesced (less CPU)
- MIDI unlearning: hardware controls can be unbound from a parameter
- Parameter tapers and displayed ranges now match MOD-UI (e.g. logarithmic)
- Global EQ now accounts for the current sample rate

### Fixed
- WiFi: fixed WPA3 support
- Fix footswitch ↔ plugin param binding updates in menus
- Fix inverted Q factor in x42 EQ panel
- Fix plugin panels not refreshing bypass on main screen (v3)
- Fix parameter dialog autoclose and system menu expand-git
- Fix non-idempotent plugin tile renders and dirty corner invalidation
- Only scan once on root wifi menu
- Fix tap tempo when bound to a footswitch
- Params could be MIDI-learned while the external MIDI port was unavailable

## [v3.2.0] - 2026-07-05
### Added
- Pedalboard signal-path routing: the main screen now derives the real plugin graph from MOD-UI and lays pedals out to reflect actual topology (linear chains, parallel splits, stereo chains, split/merge), instead of a flat list
- Live pedalboard editing: plugins added, removed, or rewired in MOD-UI now update pi-Stomp's on-screen routing graph and footswitch/control bindings immediately over WebSocket, without a full pedalboard reload
- Dedicated x42 (fil4) parametric EQ panel with a live frequency-response graph; select a band and use the encoders to tweak gain, frequency, and Q with the curve updating live
- Notes panel for pedalboard/plugin annotations, with `✎` prefix on the pedalboard grid
- New plugin panels: CAPS Noisegate, DISTRHO Compressor, Reverb (with mode seector), GX Cabinet
- More EQ plugin types (parametric, graphic, custom)
- Plugin panels can now render as non-fullscreen dialogs
- Footswitch preset switches show the snapshot name on the label and light the LCD indicator for the active snapshot
- NAM Capture panel: record amp/pedal reamp sweeps to train Neural Amp Modeler profiles, with live input/output level meters, clipping detection, and progress display
- External MIDI: route any control (footswitch, knob, expression pedal, encoder) to a real external MIDI device (e.g. Source Audio C4, Line 6 HX Stomp) via `midi_port:` config, with auto-detection by device name and automatic value sync to the external device on pedalboard load
- Long pedalboard/preset names and menu text that don't fit the LCD now scroll (ping-pong) instead of being truncated
- Recovery mode menu item in the system menu

### Changed
- Footswitches redesigned: bypass/active state shown with consistent "dot" indicators across all screens, keycap-style labels, and a recessed shrouded tray for better legibility
- Tap-tempo visual redesign
- Analytic rounded-rect rendering for plugin windows, dialogs, and the selection reticule
- Plugin window UI now consistent with menus; vertical centering for large dialogs
- NAM plugins get their own distinct "T3K" visual style, subtitle, and label
- Analog controls aligned to pedal columns
- Re-ordered system menu; most useful things up top
- More reliable clean shutdown on SIGTERM
- JACK clients now run as their own subprocess to ensure pi-Stomp never takes R/T priority

### Fixed
- Fix inverted Q factor in x42 EQ panel (thanks @maarthome!)
- Fix pedal layout overlapping
- (v3) Fix plugin panels not refreshing bypass on main screen
- Fix non-idempotent plugin tile renders
- Fix dirty corner invalidation
- Footswitch preset bindings no longer leak across pedalboard loads
- Ethernet Audio Interface dialog: stop rebuilding every 2s and on every button press, fixing unresponsive buttons and SPI-blit visual glitches
- Brighten disabled footswitch label text for legibility
- Ensure parameter menus never crash

## [v3.1.0] - 2026-06-20
### Added
- On-device (LCD) strobe tuner with mute (v3 hardware only). Defaults to longpress on footswitch C
- Sync LCD and MOD-UI using WebSocket bridge (replaces last.json polling)
- Blend mode for parameter blending between snapshots
- Optional autosync for one-time send of MIDI CCs to current analog positions
- New wifi menu with scanning, multiple saved networks and in-progress animation
- Configurable LCD SPI speed via system menu
- Unit and integration tests with test harness
- `deploy.sh` to deploy your local code to the device
- `update.sh` for git pull + uv sync on-device
- `./run_emulator.sh [v1|v2|v3]`; v3 default; requires [MOD Desktop](https://mod.audio/desktop/)

### Fixed
- Users can now enter spaces in the letter selector (used for wifi config)
- Reduced footswitch and encoder burst latency
- Fix pedalboard reload detection crash
- Fix analog endpoint clamping
- Fix WiFi open networks and hotspot switching
- Fix menu scrolling for long lists
- Various type safety and dependency fixes (pillow, numpy, pi deps)

### Changed
- Upgrade Neural Amp Modeler plugin to version 2.0 which includes support for A2 models (and quality scaling)
- Migrate dev dependencies to dependency-groups (uv)
- Add pyright type checking, ruff linting
- Move fonts to `fonts/` directory (DejaVu)

## [v3.0.5] - 2026-06-12
No functional changes relative to v3.0.4
Prior releases did not correctly declare AGPL-3.0 licensing in accordance with included components.
This release corrects that. We have superseded prior releases accordingly.

## [v3.0.4] - 2026-04-09
### Added
- Add GUIDE.md for developer documentation
- Add pyproject.toml and uv.lock for local development tooling

### Fixed
- Sync current state of analog controls on pedalboard load
- Fix loading of plugins dependent on old version of fluidsynth lib (Calf, FluidGM, BlackPearl, etc.)
- Improved handling of tweak encoders (only pop main panel if encoder pressed)

### Changed
- Change reverb on NAM pedalboard to avoid crazy loading noise burst
- Attempt to normalize volumes accross pedalboards
- Prevent multiple USB audio devices from taking over index=0
- Many pi-gen-pistomp improvements for building the OS

## [v3.0.3] - 2025-12-12
### Changed
- Improved ALSA settings to better handle hot guitar pickups

### Fixed
- Fixed shutdown action display of red pi-Stomp splash screen

## [v3.0.2] - 2025-11-05
### Added
- Add system dianostics to System Info page: SystemState, Temp, Throttled

### Fixed
- try/except with warning when LED color can't be changed (RP1 issues, etc.)
- Calculate number of minimum analog controls based on hardware version

## [v3.0.0] - 2025-10-23
### Added
- Use PIO neopixel to allow WS28 support on pi5
- Add pi5 Eeprom update script

### Changed
- Change default longpress and tap tempo assignments

### Fixed
- Fix display of analog assignments
- Fix wifi config function

## [v2.3.0-beta.1] - 2024-10-03
### Added
- Pre-built software installation
- Support for v3 hardware
- New LCD UI (v3 and v2 hardware)
- New access to global EQ (v3 and v2 hardware)
- Patchstorage for plugin management (discovery, download, install)
- Filemanager for uploading audio files, MIDI, Impulse Response, Instruments and Amp Models (eg. NAM, Aida)
- Support for tap-tempo (v3 and v2 hardware)
- Support for most all common tasks via LCD/MOD-UI (ssh not required, v3 and v2 hardware)
- Support for Pedalboard Banks (v3 and v2 hardware)
- Support for alternate footswitch actions: longpress, multi-switch (v3 and v2 hardware)
- Support for additional plugin parameter types: log, enum, bool (v3 and v2 hardware)
- Support for assignable (multi-color) LED indicators (v3 hardware only)
- Ability to update (stash and pull) sample pedalboards via git
 
### Changed
- Upgrade to RPi bookworm OS
- Upgrade to python 3.11.1
- Upgrade to MOD v1.13
- Upgrade Real-time Kernel to 6.1.54
- Switched to using Network Manager for network management
- Switched to using gpiozero instead of RPi.GPIO (for future pi5 compatibility)
- Added hardware config file (default_config.yml) validation via schema

### Fixed
- User data backup/restore to USB
- Display current Snapshot name when not Default

## [v2.1.1]
### Added
- updates for amp profiler file handling

### Fixed
- Persist of plugin presets ([Issue #55](https://github.com/TreeFallSound/pi-stomp/issues/55))
- IQAudio card 48khz fix

## [v2.1.0]
### Added
- 64-bit OS (Raspbian Lite, no longer patchboxOS)
- Realtime Kernel
- Allow footswitch to be assigned to a specific snapshot index ([Issue #35](https://github.com/TreeFallSound/pi-stomp/issues/35))

## [v2.0.2]
Last supported 32-bit patchboxOS based software
### Changed
- Improved sync of LCD with pedalboard changed made via MOD
- WiFi performance improvements
- Alternative audio card support
- Reduce memory reserved for HDMI ([Issue #30](https://github.com/TreeFallSound/pi-stomp/issues/30))
