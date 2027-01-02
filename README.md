# pi-Stomp!
[![License: AGPL v3+](https://img.shields.io/badge/License-AGPL%20v3%2B-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
#### pi-Stomp is a DIY high definition, multi-effects stompbox platform for guitar, bass and keyboards

* For more info about what it is and what it can do, check out [the user manual](https://treefallsound.github.io/pistomp-manual).
* Just got a pi-Stomp? Head to [pi-gen-pistomp](https://github.com/treefallsound/pi-gen-pistomp#quick-start) to get the latest software.
* Learn more about Tree Fall Sound at [treefallsound.com](https://treefallsound.com).

## pi-Stomp Software and Firmware
We start with a 64-bit Raspberry Pi lite operating system.  We then add MOD, which is an open source audio host & UI created by the awesome folk at moddevices.com.

The pi-Stomp hardware requires drivers to interface with the LCD, potentiometers, encoders, footswitches, MIDI, etc.

A pi-Stomp software service, mod-ala-pi-stomp, uses the drivers to monitor all input devices, to drive the LCD and to, among other things, send commands to mod-host for reading/writing pedalboard configuration information.

## License
This project is licensed under `AGPL-3.0-or-later`. See `LICENSE` for the full license text. Third-party components bundled in the OS image are listed in `THIRD_PARTY_LICENSES.md`.

This repository includes:
* the pi-Stomp hardware drivers ('pistomp' module)
* the mod-ala-pi-stomp service ('modalapistomp.py' & 'modalapi' module)

## Installing
For full installation instructions, see [this guide](https://treefallsound.github.io/pistomp-manual/building/software-install/)

Those instructions start with a pre-built pi-Stomp image.  The supporting packages are pre-installed. This is the recommended method of installation for most users.

This [pi-gen-pistomp](https://github.com/TreeFallSound/pi-gen-pistomp) repository is used to create the pre-built images. We recommend forking this for creating your own modified images.

## Installing a Python package on the device

To test a package on the device before you commit it, install it into that venv:

```bash
ssh pistomp@pistomp.local '/opt/pistomp/venvs/pi-stomp/bin/python -m pip install <package>'
```

## Running tests

Run tests using `pytest` in the virtual environment. There is a Github Actions workflow that runs this in CI as well.

If you are writing new snapshot tests, or experiencing unexpected snapshot assertion failures, try running `pytest --snapshot-update` and inspect the diff. Sometimes there are cross-platform differences; use PIL tweaks in `conftest.py` to align them.

## Running the emulator

The emulator runs the pi-Stomp UI on macOS or Linux desktop, with no Pi hardware required. In this mode, pedalboards are provided by running [MOD Desktop](https://mod.audio/desktop/) locally as well.

Building needs a C compiler, `make`, `pkg-config` and the JACK headers.

- **macOS:** install [Homebrew](https://brew.sh), which sets up the compiler (you don't need the Xcode app), then run `brew install jack pkgconf`.
- **Linux:** on Debian and Ubuntu, the packages are `build-essential`, `pkg-config` and `libjack-jackd2-dev`. Other distros have the same under similar names.

Then sync and run:

```sh
uv sync
./run_emulator.sh  # can pass v2/v3; defaults to v3
```
