# Packaging and releasing

This repo owns the `pi-stomp` Debian package: it is a standard Debian source tree, with `debian/` at its root. `pi-gen-pistomp` follows `main`, builds the package and publishes it. **Merging a new version to `main` releases it to pedals.** `CHANGELOG.md` is the source of truth; `tools/release.py` writes the version into `pyproject.toml`, `uv.lock` and `debian/changelog` from it.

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

From `pi-gen-pistomp`, on your working tree, uncommitted changes included:

```bash
./build-package-docker.sh pi-stomp --source ../pi-stomp       # writes overrides/pi-stomp_*_arm64.deb
```

CI also builds every PR; the `.deb` is the `deb` artifact of its run.

The build keeps the version at the top of `debian/changelog`, so a test package looks the same as the release. To tell them apart on the device, add an entry to `debian/changelog` before building, versioned `X.Y.Z-N+snap<UTC YYYYMMDDHHMM>`, and discard it afterwards. That sorts above the release and below the next one.

Installing the package does not restart the app:

```bash
scp overrides/pi-stomp_*_arm64.deb pistomp@pistomp.local:/tmp/
ssh pistomp@pistomp.local "sudo apt-get install -y /tmp/pi-stomp_*_arm64.deb && ps-restart"
```

To go back to the release: `sudo apt install --allow-downgrades pi-stomp=X.Y.Z-N`, then `ps-restart`.

Afterwards, remove the `.deb` from `overrides/`, or the next image build uses it.

## Cutting a release

What a merge to `main` publishes depends on the top of `debian/changelog`:

| Top version | Goes to |
|---|---|
| Already released | `trixie-unstable`, as `X.Y.Z-N+snap<time>` |
| New, with a `~pre` | `trixie-testing` |
| New, without | `trixie`: every pedal |

1. Land code changes on `main`, with their notes under `## [Unreleased]`.
2. Cut the release on a branch, or as the last commit of the PR it ships, and merge it (any merge style):
   ```bash
   uv run --no-project tools/release.py cut 3.4.3
   ```
   This renames `[Unreleased]` to `[v3.4.3] - <date>`, bumps `pyproject.toml` and `uv.lock`, and prepends a `3.4.3-0` entry to `debian/changelog` carrying every bullet of the section. `cut --pre 3.4.3` writes `3.4.3-0~preN` instead (published to `trixie-testing`) and leaves `CHANGELOG.md` and the version alone. `revision "Message."` writes `3.4.3-1` for a packaging-only change, such as a Depends bump, or a hotfix. After editing a released section's notes, `sync` rewrites its Debian entry.
3. CI's **Tag release** job tags `v3.4.3` (`v3.4.3-pre.1` for a pre-release) on the first `main` commit whose `debian/changelog` carries the version, even if the job runs late. A revision gets no tag: `v*` tags name app versions, which `git describe` reports on an expanded device. Tagging happens on `main`, not at `cut`, so a squash or rebase merge cannot leave the tag on a commit `main` never contains.
4. Once CI passes, its **Publish** job starts `pi-gen-pistomp`'s `packages` workflow, which publishes the GitHub Release `debpkg/pi-stomp/3.4.3-0` and the apt index. It builds the commit that added the version, so work merged after the cut stays out of 3.4.3.
5. Devices pick it up on their next `apt upgrade` (or via the `pistomp-recovery` Update-packages menu).

A pre-release runs the same steps with `cut --pre`, and test devices on `trixie-testing` get it. The later `cut 3.4.3` releases `main` as it is then, so anything merged after the pre-release ships untested; cut another `--pre` first if it should not.

If **Publish** fails, `pi-gen-pistomp`'s nightly run publishes instead. That run takes `main` as it is and does not look at CI here. The token **Publish** uses, and how to publish by hand, are in `pi-gen-pistomp/docs/source-repos.md`.

There is no un-merging a release: apt never downgrades. Fix it with a newer version. To ship only the fix, without what is queued on `main`, follow `pi-gen-pistomp/docs/HOTFIX.md`; afterwards `release.py port <ref>` copies the hotfix's changelog entries to `main`.

CI runs `tools/release.py check`: `pyproject.toml`, `uv.lock`, the newest released `CHANGELOG.md` heading and the top `debian/changelog` version must agree (a `~pre` may run ahead), Debian entries must run newest to oldest, and the release's `X.Y.Z-0` entry must be exactly what `cut` would write.

The other half of the pipeline (suites, snapshots, image channels) is documented in `pi-gen-pistomp/docs/OTA.md`.
