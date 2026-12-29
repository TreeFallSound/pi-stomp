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

"""Cut pi-stomp releases. CHANGELOG.md is the source; pyproject.toml, uv.lock and
debian/changelog follow it.

    uv run --no-project tools/release.py cut 3.4.3            # release
    uv run --no-project tools/release.py cut --pre 3.4.3      # pre-release (trixie-testing)
    uv run --no-project tools/release.py revision "Message."  # packaging change or hotfix
    uv run --no-project tools/release.py sync                 # after editing released notes
    uv run --no-project tools/release.py port <ref>           # bring a hotfix branch's entries to main
    uv run --no-project tools/release.py check                # CI: everything agrees
    uv run --no-project tools/release.py tag                  # CI on main: tag the new version

`cut` turns [Unreleased] into [vX.Y.Z] and writes a debian/changelog entry X.Y.Z-0
carrying every bullet of that section. `cut --pre` writes X.Y.Z-0~preN from
[Unreleased] and leaves CHANGELOG.md and the version alone. `revision` bumps the
Debian revision (X.Y.Z-1, -2, ...) for a packaging change, such as a Depends bump,
or a hotfix. `sync` rewrites the newest release's X.Y.Z-0 entry from its
CHANGELOG.md section, in place. `port` copies the entries only <ref> has, in version
order; pi-gen-pistomp/docs/HOTFIX.md says when.

Merging a new version to main releases it: CI there has pi-gen-pistomp build and
publish the main commit that added the version. CI also tags that commit vX.Y.Z,
or vX.Y.Z-pre.N for a pre-release; a revision gets no tag, since v* tags name app
versions for `git describe`.
"""

from __future__ import annotations

import argparse
import datetime
import email.utils
import math
import os
import re
import subprocess
import sys
import textwrap
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG_MD = ROOT / "CHANGELOG.md"
DEBIAN_CHANGELOG = ROOT / "debian" / "changelog"
PYPROJECT = ROOT / "pyproject.toml"
UV_LOCK = ROOT / "uv.lock"

PACKAGE = "pi-stomp"
UNRELEASED = "Unreleased"
WIDTH = 80

_SECTION = re.compile(r"^## \[(?P<name>[^\]]+)\](?: - (?P<date>\d{4}-\d{2}-\d{2}))?\s*$")
_GROUP = re.compile(r"^### (?P<name>.+?)\s*$")
_RELEASED = re.compile(r"^v(?P<version>\d+\.\d+\.\d+)$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_DEB_VERSION = re.compile(r"^(?P<upstream>\d+\.\d+\.\d+)-(?P<revision>\d+)(?:~pre(?P<pre>\d+))?$")
_DEB_ORDER = re.compile(r"^(?P<upstream>\d+(?:\.\d+)*)-(?P<revision>\d+)(?:~pre(?P<pre>\d+))?$")
_DEB_HEADER = re.compile(rf"^{re.escape(PACKAGE)} \((?P<version>[^)]+)\) (?P<dist>[^;]+); urgency=\S+$")
_DEB_TRAILER = re.compile(r"^ -- .+$")
_DEB_START = re.compile(rf"^(?={re.escape(PACKAGE)} \()", re.MULTILINE)
_MD_START = re.compile(r"^(?=## \[v\d+\.\d+\.\d+\])", re.MULTILINE)
_PYPROJECT_VERSION = re.compile(r'^version = "(?P<version>[^"]+)"$', re.MULTILINE)
_LOCK_VERSION = re.compile(rf'^(name = "{re.escape(PACKAGE)}"\nversion = )"(?P<version>[^"]+)"$', re.MULTILINE)


class ReleaseError(Exception):
    pass


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


def _git(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(ROOT), *argv], capture_output=True, text=True, check=False)


@dataclass(frozen=True)
class Group:
    name: str
    bullets: tuple[str, ...]


@dataclass(frozen=True)
class Section:
    name: str
    lines: tuple[str, ...]

    @property
    def version(self) -> str | None:
        m = _RELEASED.match(self.name)
        return m["version"] if m else None

    def groups(self) -> tuple[Group, ...]:
        groups: list[Group] = []
        name: str | None = None
        bullets: list[str] = []

        def close() -> None:
            if name is not None and bullets:
                groups.append(Group(name, tuple(bullets)))

        for line in self.lines:
            g = _GROUP.match(line)
            if g:
                close()
                name, bullets = g["name"], []
            elif line.startswith("- "):
                if name is None:
                    raise ReleaseError(f"[{self.name}]: bullet outside a ### group: {line!r}")
                bullets.append(line[2:].strip())
            elif line.startswith((" ", "\t")) and line.strip() and bullets:
                bullets[-1] += " " + line.strip()
            elif line.strip():
                raise ReleaseError(f"[{self.name}]: not a ### group or a bullet: {line!r}")
        close()
        return tuple(groups)


def parse_changelog_md(text: str) -> tuple[Section, ...]:
    sections: list[Section] = []
    name: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        m = _SECTION.match(line)
        if m:
            if name is not None:
                sections.append(Section(name, tuple(lines)))
            name, lines = m["name"], []
        elif name is not None:
            lines.append(line)
    if name is not None:
        sections.append(Section(name, tuple(lines)))
    return tuple(sections)


def newest_release(sections: tuple[Section, ...]) -> Section:
    for s in sections:
        if s.version is not None:
            return s
    raise ReleaseError("CHANGELOG.md has no released ## [vX.Y.Z] section")


def unreleased(sections: tuple[Section, ...]) -> Section:
    if not sections or sections[0].name != UNRELEASED:
        raise ReleaseError(f"CHANGELOG.md must open with ## [{UNRELEASED}]")
    return sections[0]


def _plain(markdown: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", markdown)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    return re.sub(r"__([^_]+)__", r"\1", text)


def _bullet(text: str) -> str:
    return textwrap.fill(
        text,
        width=WIDTH,
        initial_indent="  * ",
        subsequent_indent="    ",
        break_long_words=False,
        break_on_hyphens=False,
    )


def render_body(groups: tuple[Group, ...]) -> str:
    return "\n\n".join("\n".join([f"  [ {g.name} ]", *(_bullet(_plain(b)) for b in g.bullets)]) for g in groups)


@dataclass(frozen=True)
class DebVersion:
    upstream: str
    revision: int
    pre: int | None

    @staticmethod
    def parse(text: str) -> DebVersion:
        m = _DEB_VERSION.match(text)
        if not m:
            raise ReleaseError(f"debian/changelog version {text!r} is not X.Y.Z-N[~preN]")
        return DebVersion(m["upstream"], int(m["revision"]), int(m["pre"]) if m["pre"] else None)

    def __str__(self) -> str:
        pre = f"~pre{self.pre}" if self.pre is not None else ""
        return f"{self.upstream}-{self.revision}{pre}"

    @property
    def tag(self) -> str | None:
        if self.revision != 0:
            return None
        return f"v{self.upstream}" if self.pre is None else f"v{self.upstream}-pre.{self.pre}"


DebOrder = tuple[tuple[int, ...], int, float]


def _deb_order(version: str) -> DebOrder:
    # Looser than DebVersion: the oldest entries are X.Y-N.
    m = _DEB_ORDER.match(version)
    if not m:
        raise ReleaseError(f"debian/changelog version {version!r} is not X.Y.Z-N[~preN]")
    return _key(m["upstream"]), int(m["revision"]), int(m["pre"]) if m["pre"] else math.inf


@dataclass(frozen=True)
class DebEntry:
    version: str
    dist: str
    body: str


def parse_debian_changelog(text: str) -> tuple[DebEntry, ...]:
    entries: list[DebEntry] = []
    header: re.Match[str] | None = None
    body: list[str] = []
    for line in text.splitlines():
        if header is None:
            header = _DEB_HEADER.match(line)
            body = []
            if header is None and line.strip():
                raise ReleaseError(f"debian/changelog: expected an entry header, got {line!r}")
        elif _DEB_TRAILER.match(line):
            entries.append(DebEntry(header["version"], header["dist"], "\n".join(body).strip("\n")))
            header = None
        else:
            body.append(line)
    if header is not None:
        raise ReleaseError(f"debian/changelog: entry {header['version']} has no ' -- ' trailer")
    if not entries:
        raise ReleaseError("debian/changelog has no entries")
    return tuple(entries)


def _maintainer() -> str:
    def git(key: str) -> str:
        try:
            return subprocess.run(
                ["git", "-C", str(ROOT), "config", key], capture_output=True, text=True, check=False
            ).stdout.strip()
        except OSError:
            return ""

    name = os.environ.get("DEBFULLNAME") or git("user.name")
    mail = os.environ.get("DEBEMAIL") or git("user.email")
    return f"{name} <{mail}>" if name and mail else f"{PACKAGE} <noreply@github.com>"


def render_entry(version: DebVersion, dist: str, body: str) -> str:
    stamp = email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc))
    return f"{PACKAGE} ({version}) {dist}; urgency=medium\n\n{body}\n\n -- {_maintainer()}  {stamp}\n\n"


def pyproject_version(text: str) -> str:
    return str(tomllib.loads(text)["project"]["version"])


def lock_version(text: str) -> str:
    m = _LOCK_VERSION.search(text)
    if not m:
        raise ReleaseError(f"uv.lock has no {PACKAGE} package entry")
    return m["version"]


def check() -> list[str]:
    sections = parse_changelog_md(CHANGELOG_MD.read_text())
    unreleased(sections)
    release = newest_release(sections)
    released = release.version
    assert released is not None
    entries = parse_debian_changelog(DEBIAN_CHANGELOG.read_text())
    errors: list[str] = []

    project = pyproject_version(PYPROJECT.read_text())
    if project != released:
        errors.append(f"pyproject.toml is {project}; CHANGELOG.md's newest release is {released}")
    locked = lock_version(UV_LOCK.read_text())
    if locked != project:
        errors.append(f"uv.lock records {PACKAGE} {locked}; pyproject.toml is {project}")

    for newer, older in zip(entries, entries[1:]):
        if _deb_order(newer.version) <= _deb_order(older.version):
            errors.append(f"debian/changelog lists {newer.version} above {older.version}; newest goes first")

    top = DebVersion.parse(entries[0].version)
    if top.pre is None and top.upstream != released:
        errors.append(f"debian/changelog's top entry is {top}; CHANGELOG.md's newest release is {released}")
    if top.pre is not None and _key(top.upstream) <= _key(released):
        errors.append(f"debian/changelog's top entry {top} is a pre-release of {top.upstream}, already released")

    target = f"{released}-0"
    entry = next((e for e in entries if e.version == target), None)
    if entry is None:
        errors.append(f"debian/changelog has no {target} entry for [v{released}]")
    elif entry.body != render_body(release.groups()):
        errors.append(
            f"debian/changelog's {target} entry does not match CHANGELOG.md [v{released}]; "
            "edit CHANGELOG.md and run `tools/release.py sync`, never the Debian entry"
        )
    return errors


def _write_app_version(version: str) -> None:
    pyproject, n_py = _PYPROJECT_VERSION.subn(f'version = "{version}"', PYPROJECT.read_text(), count=1)
    lock, n_lock = _LOCK_VERSION.subn(rf'\g<1>"{version}"', UV_LOCK.read_text(), count=1)
    if n_py != 1 or n_lock != 1:
        raise ReleaseError("could not find the version in pyproject.toml or uv.lock")
    PYPROJECT.write_text(pyproject)
    UV_LOCK.write_text(lock)


def cut(version: str, pre: bool) -> str:
    if not _SEMVER.match(version):
        raise ReleaseError(f"{version!r} is not X.Y.Z")
    md = CHANGELOG_MD.read_text()
    sections = parse_changelog_md(md)
    pending = unreleased(sections)
    released = newest_release(sections).version
    assert released is not None
    if _key(version) <= _key(released):
        raise ReleaseError(f"{version} is not newer than the released {released}")
    groups = pending.groups()
    if not groups:
        raise ReleaseError(f"[{UNRELEASED}] has no bullets to release")

    deb = DEBIAN_CHANGELOG.read_text()
    top_entry = parse_debian_changelog(deb)[0]
    top = DebVersion.parse(top_entry.version)

    if pre:
        n = top.pre + 1 if top.pre is not None and top.upstream == version else 1
        new = DebVersion(version, 0, n)
        DEBIAN_CHANGELOG.write_text(render_entry(new, top_entry.dist, render_body(groups)) + deb)
        return str(new)

    heading = f"## [{UNRELEASED}]"
    today = datetime.date.today().isoformat()
    md = md.replace(heading, f"{heading}\n\n## [v{version}] - {today}", 1)

    new = DebVersion(version, 0, None)
    entry = render_entry(new, top_entry.dist, render_body(groups))
    _write_app_version(version)
    CHANGELOG_MD.write_text(md)
    DEBIAN_CHANGELOG.write_text(entry + deb)
    return str(new)


def sync() -> str:
    release = newest_release(parse_changelog_md(CHANGELOG_MD.read_text()))
    target = f"{release.version}-0"
    lines = DEBIAN_CHANGELOG.read_text().splitlines(keepends=True)
    start = next(
        (i for i, line in enumerate(lines) if (m := _DEB_HEADER.match(line.rstrip("\n"))) and m["version"] == target),
        None,
    )
    if start is None:
        raise ReleaseError(f"debian/changelog has no {target} entry")
    end = next(i for i in range(start + 1, len(lines)) if _DEB_TRAILER.match(lines[i]))
    lines[start + 1 : end] = [f"\n{render_body(release.groups())}\n\n"]
    DEBIAN_CHANGELOG.write_text("".join(lines))
    return target


def revision(message: str) -> str:
    deb = DEBIAN_CHANGELOG.read_text()
    top_entry = parse_debian_changelog(deb)[0]
    top = DebVersion.parse(top_entry.version)
    if top.pre is not None:
        raise ReleaseError(f"top entry {top} is a pre-release; release it with `cut` first")
    new = DebVersion(top.upstream, top.revision + 1, None)
    DEBIAN_CHANGELOG.write_text(render_entry(new, top_entry.dist, _bullet(message.strip())) + deb)
    return str(new)


def _show(ref: str, path: Path) -> str:
    shown = _git("show", f"{ref}:{path.relative_to(ROOT)}")
    if shown.returncode != 0:
        raise ReleaseError(shown.stderr.strip())
    return shown.stdout


def _deb_block_order(block: str) -> DebOrder:
    return _deb_order(parse_debian_changelog(block)[0].version)


def _md_block_order(block: str) -> DebOrder:
    return _deb_order(f"{newest_release(parse_changelog_md(block)).version}-0")


def _merge(ours: str, theirs: str, start: re.Pattern[str], order: Callable[[str], DebOrder]) -> tuple[str, list[str]]:
    head, *blocks = start.split(ours)
    have = {order(b) for b in blocks}
    added = [b for b in start.split(theirs)[1:] if order(b) not in have]
    for block in added:
        at = next((i for i, b in enumerate(blocks) if order(b) < order(block)), len(blocks))
        blocks.insert(at, block)
    return head + "".join(blocks), added


def port(ref: str) -> tuple[list[str], bool]:
    """The versions copied from ref, newest first, and whether one is now the top entry."""
    deb, deb_added = _merge(DEBIAN_CHANGELOG.read_text(), _show(ref, DEBIAN_CHANGELOG), _DEB_START, _deb_block_order)
    versions = [parse_debian_changelog(b)[0].version for b in deb_added]
    for v in versions:
        name = DebVersion.parse(v).tag
        # CI tags the top version on main, which is not the commit a hotfix was built from.
        if name is not None and _git("rev-parse", "-q", "--verify", f"refs/tags/{name}").returncode != 0:
            raise ReleaseError(f"no tag {name}; fetch tags, or run `tools/release.py tag` on {ref} and push it")

    md, md_added = _merge(CHANGELOG_MD.read_text(), _show(ref, CHANGELOG_MD), _MD_START, _md_block_order)
    if md_added:
        released = newest_release(parse_changelog_md(md)).version
        assert released is not None
        _write_app_version(released)
        CHANGELOG_MD.write_text(md)
    DEBIAN_CHANGELOG.write_text(deb)
    return versions, parse_debian_changelog(deb)[0].version in versions


def tag() -> str | None:
    top_entry = parse_debian_changelog(DEBIAN_CHANGELOG.read_text())[0]
    name = DebVersion.parse(top_entry.version).tag
    if name is None:
        return None

    if _git("rev-parse", "-q", "--verify", f"refs/tags/{name}").returncode == 0:
        return None
    # A shallow clone's root commit appears to add every line.
    if _git("rev-parse", "--is-shallow-repository").stdout.strip() != "false":
        raise ReleaseError("tag needs full history; fetch with fetch-depth: 0")
    # The first main commit carrying the header, not HEAD: a run that comes late
    # (failed tests, a cancelled run) must not tag commits merged after the cut.
    header = f"{PACKAGE} ({top_entry.version}) {top_entry.dist};"
    found = _git(
        "log", "--first-parent", "--diff-merges=first-parent", "--reverse", "--format=%H",
        "-S", header, "HEAD", "--", str(DEBIAN_CHANGELOG.relative_to(ROOT)),
    )  # fmt: skip
    commits = found.stdout.split()
    if found.returncode != 0 or not commits:
        raise ReleaseError(f"no commit on HEAD's first-parent history adds {header!r}")
    made = _git("tag", "-a", name, commits[0], "-m", f"{PACKAGE} {top_entry.version}\n\n{top_entry.body}")
    if made.returncode != 0:
        raise ReleaseError(f"git tag {name}: {made.stderr.strip()}")
    return name


def _next_steps(version: str) -> str:
    who = "testers" if DebVersion.parse(version).pre is not None else "every pedal"
    return f"Merging this to main releases {version} to {who}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_cut = sub.add_parser("cut", help="release [Unreleased] as X.Y.Z")
    p_cut.add_argument("version")
    p_cut.add_argument("--pre", action="store_true", help="write X.Y.Z-0~preN; leave CHANGELOG.md alone")
    p_rev = sub.add_parser("revision", help="Debian revision, for a packaging change or a hotfix")
    p_rev.add_argument("message")
    sub.add_parser("sync", help="rewrite the newest release's Debian entry from CHANGELOG.md")
    p_port = sub.add_parser("port", help="copy a published hotfix's changelog entries from its branch")
    p_port.add_argument("ref")
    sub.add_parser("check", help="fail unless every version source agrees")
    sub.add_parser("tag", help="CI on main: tag the commit that added the new version; prints the tag")
    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            errors = check()
            for e in errors:
                print(f"error: {e}", file=sys.stderr)
            return 1 if errors else 0
        if args.command == "tag":
            made = tag()
            if made is not None:
                print(made)
        elif args.command == "cut":
            version = cut(args.version, args.pre)
            print(f"debian/changelog: {version}\n{_next_steps(version)}")
        elif args.command == "sync":
            print(f"debian/changelog: {sync()}")
        elif args.command == "port":
            versions, on_top = port(args.ref)
            print(f"ported: {', '.join(versions) or 'nothing'}")
            if on_top:
                print(f"{versions[0]} is now the top entry. Merge only once it is published, or main ships as {versions[0]}.")
        else:
            version = revision(args.message)
            print(f"debian/changelog: {version}\n{_next_steps(version)}")
    except ReleaseError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
