# Deploying to a device

Use this to try a working tree on real hardware. It is not a release; for that, see `releasing.md`.

```bash
./deploy.sh                              # pistomp@pistomp.local
PISTOMP_HOST=192.168.1.50 ./deploy.sh    # another device; PISTOMP_USER also works
```

`deploy.sh` rsyncs the working tree, uncommitted changes included, to `/home/pistomp/pi-stomp/`, compiles the JACK clients in `pistomp/native/` there, restarts `mod-ala-pi-stomp`, and prints about two seconds of logs. It exits non-zero if the service is not active by then. The app takes longer than that to load, so follow the logs before calling a deploy good.

Stock images have no compiler, so the first deploy that needs one installs `make`, `gcc`, `libc6-dev` and `pkg-config` with `apt`: about 40 MB to download, 140 MB on disk. The device must be online for that. If the install fails, `deploy.sh` stops before copying anything; install a `.deb` instead.

Before copying, it installs into the device venv any version pinned in `uv.lock` (runtime and `hardware` extra) that the venv lacks. It needs `uv` on your machine, and the device must be online only if something is missing. It never removes a package, but deploying an older tree moves its pins back. It installs wheels only, so a new or changed package without one (currently `lgpio`, `python-rtmidi`, `rpi-ws281x`, `spidev` and `sysv-ipc`) stops the deploy: install a `.deb` instead.

It runs with `--delete`: files edited or added on the device are lost. Prefer it to `scp`, which leaves deleted and renamed modules behind.

## What it does not ship

| Skipped | To test a change to it |
|---|---|
| `pyproject.toml`, `uv.lock` | Not copied, but their pinned versions are installed: see above |
| `setup/`, `*.yml`, `*.yaml` | Copy it by hand; the live config is `~/data/config/default_config.yml` |
| `*.json`, including `ui/config.json` | `scp` it to the same path |
| `debian/` (service unit, `postinst`, Depends) | Build and install the `.deb`: see `releasing.md` |

The next `apt upgrade` of `pi-stomp` overwrites a deployed tree. Until then the version in **About** carries a `*`, because the files no longer match the installed package.

## On the device

```bash
ssh pistomp@pistomp.local "ps-restart"                          # restart the service
ssh pistomp@pistomp.local "journalctl -u mod-ala-pi-stomp -f"   # live logs
ssh pistomp@pistomp.local "ps-record-lcd --still"               # LCD screenshot
```

`ps-record-lcd --still` writes `~/pistomp_capture_YYYYMMDD_HHMMSS.png`. `-o FILE` overrides the name; dropping `--still` records `.mp4` until Ctrl+C. When pi-Stomp crashes, the recording holds the last frame and carries on with `pistomp-recovery`. It ends if nothing draws for 10 s, and pi-Stomp takes longer than that to start on a v2. It is a symlink to `util/record_lcd.py`, installed by the `pi-gen-pistomp` image build.

The unit allows 3 starts in 60 s, then fails over to `pistomp-recovery`. Rapid redeploys count towards that limit as well as crashes.

To work in git on the device instead, run `~/pi-stomp/util/expand-git.sh`. It turns the packaged tree into a real repo, and `pistomp-recovery` then refuses to upgrade `pi-stomp` until `util/contract-git.sh` reverts it.
