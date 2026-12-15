#!/usr/bin/env python3

# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

# Configure logging BEFORE any imports to ensure it takes effect
import logging
import sys
import shutil
import subprocess
import threading

# Set up logging with format that works well with systemd journal
logging.basicConfig(
    level=logging.INFO,  # Default level, will be overridden by CLI arg
    format="%(levelname)s:%(name)s:%(message)s",
    stream=sys.stderr,
)

import argparse
import os
import signal
import time

# SDL takes over SIGTERM when the LCD starts and turns it into a quit event that nothing
# reads. Until the main loop installs its own handler, a stop then hangs until systemd's
# SIGKILL, and the unit fails into recovery. Keep the default action (exit) until then.
os.environ.setdefault("SDL_NO_SIGNAL_HANDLERS", "1")

from rtmidi.midiutil import open_midioutput

from modalapi.pedalboard_monitor import write_last_json

from pistomp.audio_backend import AudioBackend
from pistomp.audiocard import Audiocard
import pistomp.audiocardfactory as Audiocardfactory
import pistomp.config as config
import pistomp.handlerfactory as Handlerfactory
import pistomp.hardwarefactory as Hardwarefactory

EMULATOR_HOSTS = ("emulator_v2", "emulator_v3")


def stamp_audio_setup() -> None:
    """jackd runs the configured card: make boot and config recovery's checkpoint.
    Only a choice that has run is stamped, so Reset to Checkpoint can undo one that did not."""

    def run() -> None:
        try:
            subprocess.run(["pistomp-stamp", "stamp", "--facet", "boot", "--facet", "config"], check=False)
        except OSError:
            logging.debug("pistomp-stamp failed", exc_info=True)

    threading.Thread(target=run, name="stamp", daemon=True).start()


def main():
    sys.settrace

    # Command line parsing
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--log",
        "-l",
        nargs="+",
        help="Provide logging level. Example --log debug'",
        default="info",
        choices=["debug", "info", "warning", "error", "critical"],
    )
    parser.add_argument(
        "--host",
        nargs="+",
        help="Plugin host to use. Example --host mod'",
        default=["mod"],
        choices=["mod", "emulator_v2", "emulator_v3"],
    )
    parser.add_argument(
        "--tuner-source",
        default=None,
        help="Audio source for tuner: 'jack' or 'tone:<hz>' (e.g. tone:440). Defaults to 'tone:440' on emulator, 'jack' otherwise.",
    )

    args = parser.parse_args()

    # Handle Log Level - override the default INFO level set at startup
    level_config = {
        "debug": logging.DEBUG,
        "info": logging.INFO,
        "warning": logging.WARNING,
        "error": logging.ERROR,
        "critical": logging.CRITICAL,
    }
    log = args.log[0]
    log_level = level_config[log] if log in level_config else None
    if log_level:
        print("Log level now set to: %s" % logging.getLevelName(log_level))
        logging.getLogger().setLevel(log_level)

    # Disable websockets library debug logging (too noisy)
    logging.getLogger("websockets").setLevel(logging.WARNING)

    # Current Working Dir
    cwd = os.path.dirname(os.path.realpath(__file__))

    # Handler object
    handler = None
    midiout = None

    cfg: config.ConfigDocument | None = None
    audiocard: Audiocard | None = None
    backend = AudioBackend()

    is_emulator = args.host[0] in EMULATOR_HOSTS

    if not is_emulator:
        factory = Audiocardfactory.Audiocardfactory(cwd)
        backend = AudioBackend.read()
        audiocard = factory.create(backend)

        # MIDI initialization
        # Prompts user for MIDI input port, unless a valid port number or name
        # is given as the first argument on the command line.
        # API backend defaults to ALSA on Linux.
        # TODO discover and use the thru port (seems to be 14:0 on my system)
        # shouldn't need to aconnect, just send msgs directly to the thru port
        port = 0  # TODO get this (the Midi Through port) programmatically
        # port = sys.argv[1] if len(sys.argv) > 1 else None
        try:
            midiout, port_name = open_midioutput(port)
        except (EOFError, KeyboardInterrupt):
            sys.exit()

        # Load the default config
        # cfg used by factories to determine which handler and hardware objects to create
        # Hardware object uses cfg to know how to initialize the hardware elements
        cfg = config.load_default_cfg()

    if args.host[0] == "mod":
        if shutil.which("pistomp-stamp") is None:
            logging.warning("pistomp-stamp not found on PATH — stamping disabled")

        # Create singleton Mod handler
        handlerfactory = Handlerfactory.Handlerfactory()
        handler = handlerfactory.create(cfg, audiocard, cwd)
        if handler is None:
            logging.error("Cannot create handler for the version specified in configuration file")
            sys.exit()

        # Initialize hardware (Footswitches, Encoders, Analog inputs, etc.)
        factory = Hardwarefactory.Hardwarefactory()
        hw = factory.create(cfg, handler, midiout)
        handler.add_hardware(hw)

        # Load all pedalboard info (titles/bundles; graphs hydrate on selection)
        handler.load_banks()
        handler.load_pedalboards()

        # Load the current pedalboard as "current"
        current_pedal_board_bundle = handler.get_current_pedalboard_bundle_path()
        if current_pedal_board_bundle and current_pedal_board_bundle not in handler.pedalboards:
            logging.warning(
                "last.json points to unknown pedalboard '%s' (deleted or renamed?); "
                "falling back to first known pedalboard",
                current_pedal_board_bundle,
            )
            current_pedal_board_bundle = None
        if not current_pedal_board_bundle:
            # last.json missing/malformed, or points to a pedalboard that no longer exists
            if not handler.pedalboard_list:
                logging.error("No pedalboards found; cannot recover from missing/malformed last.json")
                sys.exit(1)
            pb = handler.pedalboard_list[0]
            write_last_json(handler.last_json_monitor.path, pb.bundle)
            handler.last_json_monitor.reset()
            handler.pedalboard_change(pb)
            handler.set_current_pedalboard(pb)
        else:
            handler.set_current_pedalboard(handler.pedalboards[current_pedal_board_bundle])

        # Load system info.  This can take a few seconds
        handler.system_info_load()
        handler.start_audio_services()

    elif is_emulator:
        from emulator.bootstrap import bootstrap_emulator

        handler, midiout = bootstrap_emulator(args.host[0], cwd)

    assert handler is not None

    handler.maybe_show_welcome()

    if not is_emulator and args.tuner_source:
        handler.set_tuner_source_spec(args.tuner_source)

    logging.info("Entering main loop. Press Control-C to exit.")
    period = 0
    # Fixed 10 ms base cadence (100 Hz) for the control critical path. The loop is
    # paced to an absolute deadline grid — work runs first, then we sleep only the
    # remainder — so the rate stays at 100 Hz regardless of per-iteration draw cost
    # instead of sagging as draw is added on top of a flat sleep. Steady cadence
    # also means a constant dt for the strobe, so its phase advances evenly (no
    # judder). Per-SPI display rate is handled separately by lcd_poll_divisor.
    BASE_PERIOD_S = 0.01
    next_tick = time.monotonic()

    # respond quickly to signal handler
    signal.signal(signal.SIGTERM, lambda sig, frame: sys.exit(0))

    try:
        # startup actions
        handler.poll_system_info()
        if args.host[0] == "mod" and not is_emulator and backend.runs_configured_card:
            stamp_audio_setup()

        # main loop
        while True:
            handler.poll_controls()
            handler.poll_ws_messages()  # drain inbound WS every tick for instant bypass/snapshot indicators
            handler.audiocard.poll_store()  # debounced alsactl store; see Audiocard.STORE_IDLE_S

            # For less frequent events
            period += 1
            if period % 2 == 0:
                handler.poll_indicators()
            # LCD polling frequency adapts to SPI speed (24MHz→80ms, 48MHz→40ms, 56MHz→30ms)
            if period % handler.lcd_poll_divisor == 0:
                handler.poll_lcd_updates()
            if period % 100 == 0:
                handler.poll_modui_changes()
            if period % 200 == 0:
                handler.poll_wifi()
                handler.poll_bluetooth()
                handler.poll_ethernet()
            if period > 6000:  # every 60 seconds (when sleep = 0.01)
                handler.poll_system_info()
                period = 0

            # Sleep only the remainder of the period; if a heavy iteration overran,
            # resync to now so lag never accumulates into a backlog.
            next_tick += BASE_PERIOD_S
            sleep = next_tick - time.monotonic()
            if sleep > 0:
                time.sleep(sleep)
            else:
                next_tick = time.monotonic()

    except KeyboardInterrupt:
        logging.info("keyboard interrupt")
    finally:
        logging.info("Exit.")
        handler.audiocard.flush_store()  # a debounced store must not die with the loop
        if midiout:
            midiout.close_port()
        handler.cleanup()
        del handler
        logging.info("Completed cleanup")


if __name__ == "__main__":
    main()
