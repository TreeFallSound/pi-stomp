# Packaging and releasing

This repo owns the `pi-stomp` Debian package: `debian/` and `build.sh` live at its root, and `pi-gen-pistomp` checks it out as the `debpkgs/pi-stomp` submodule, which tracks `main`. `CHANGELOG.md` is the source of truth; `tools/release.py` writes the version into `pyproject.toml`, `uv.lock` and `debian/changelog` from it.

## Where a change goes

| Change | Edit |
|---|---|
| User-visible behaviour | A bullet under `## [Unreleased]` in `CHANGELOG.md` |
| Python dependency | `pyproject.toml`, then `uv lock`. The build uses `--locked`, so a stale lock fails it |
| Debian dependency | `debian/control`, then `release.py revision "Message."` |
| Service unit, install steps | `debian/pi-stomp.mod-ala-pi-stomp.service`, `debian/postinst`, `debian/rules` |
| First boot, enabling services, `ps-*` helpers | Not here: `pi-gen-pistomp/stage2/05-pistomp` |

Never edit `debian/changelog` by hand. It is generated from `CHANGELOG.md`, and CI's `release.py check` fails on drift.

## Building the .deb locally

`build.sh` does not run from a standalone checkout: it sources `pi-gen-pistomp`'s `scripts/build-common.sh` from two directories up. Push your commit, then from `pi-gen-pistomp`:

```bash
./scripts/update-submodules.sh debpkgs/pi-stomp <branch, tag or full SHA>
./build-package-docker.sh pi-stomp       # writes overrides/pi-stomp_*_arm64.deb
```

The build keeps the version at the top of `debian/changelog`, so a test package looks the same as the release. To tell them apart on the device, add an entry to the submodule's `debian/changelog` before building, versioned `X.Y.Z-N+snap<UTC YYYYMMDDHHMM>`. That sorts above the release and below the next one.

Installing the package does not restart the app:

```bash
scp overrides/pi-stomp_*_arm64.deb pistomp@pistomp.local:/tmp/
ssh pistomp@pistomp.local "sudo apt-get install -y /tmp/pi-stomp_*_arm64.deb && ps-restart"
```

To go back to the release: `sudo apt install --allow-downgrades pi-stomp=X.Y.Z-N`, then `ps-restart`.

Stage the pin with the first command rather than checking the submodule out by hand: the build runs `git submodule update`, which resets it to the staged pin. Afterwards, unstage the pin, discard the changelog entry, and remove the `.deb` from `overrides/`, or the next image build uses it.

## Cutting a release

Merging to `main` never publishes anything: a package is released only when `pi-gen-pistomp` pins a commit whose `debian/changelog` version has not been released yet.

1. Land code changes on `pi-stomp#main`, with their notes under `## [Unreleased]`.
2. Cut the release on a branch and merge it (any merge style):
   ```bash
   uv run --no-project tools/release.py cut 3.4.3
   ```
   This renames `[Unreleased]` to `[v3.4.3] - <date>`, bumps `pyproject.toml` and `uv.lock`, and prepends a `3.4.3-0` entry to `debian/changelog` carrying every bullet of the section. `cut --pre 3.4.3` writes `3.4.3-0~preN` instead (published to `trixie-testing`) and leaves `CHANGELOG.md` and the version alone. `revision "Message."` writes `3.4.3-1` for a packaging-only change, such as a Depends bump. After editing a released section's notes, `sync` rewrites its Debian entry.
3. CI's **Tag release** job tags `v3.4.3` (`v3.4.3-pre.1` for a pre-release) on the first `main` commit whose `debian/changelog` carries the version, even if the job runs late. A revision gets no tag: `v*` tags name app versions, which `git describe` reports on an expanded device. Tagging happens on `main`, not at `cut`, so a squash or rebase merge cannot leave the tag on a commit `main` never contains.
4. Release it from `pi-gen-pistomp` with a PR of its own that pins the tag (or, for a revision, the merged commit):
   ```bash
   ./scripts/update-submodules.sh debpkgs/pi-stomp v3.4.3
   ```
   The PR's `plan` check shows `release 3.4.3-0`; merging it publishes the GitHub Release `debpkg/pi-stomp/3.4.3-0` and the `gh-pages` apt index. Pinning the tag, not `main`'s tip, keeps commits that landed after the cut out of 3.4.3.
5. Devices pick it up on their next `apt upgrade` (or via the `pistomp-recovery` Update-packages menu).

A pre-release runs the same steps: `cut --pre`, CI tags `v3.4.3-pre.1`, pin that tag, and test devices on `trixie-testing` get it. The later `cut 3.4.3` releases `main` as it is then, so anything merged after the pre-release ships untested; cut another `--pre` first if it should not.

Between releases, the daily `chore/update-submodules` PR advances the pin to `main`'s tip; merging it publishes a `trixie-unstable` snapshot. If that pin crosses an unreleased version, the PR title starts with `Release pi-stomp <ver>`: merging it is the release.

CI runs `tools/release.py check`: `pyproject.toml`, `uv.lock`, the newest released `CHANGELOG.md` heading and the top `debian/changelog` version must agree (a `~pre` may run ahead), and the release's `X.Y.Z-0` entry must be exactly what `cut` would write.

The other half of the pipeline (suites, snapshots, image channels) is documented in `pi-gen-pistomp/docs/OTA.md`.
