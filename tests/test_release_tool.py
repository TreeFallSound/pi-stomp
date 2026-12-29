from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools import release

MD = """# Changelog

## [Unreleased]

### Fixed
- Queued on main.

## [v1.0.0] - 2026-01-01

### Added
- First.

## [v0.9] - 2025-01-01

### Added
- Before X.Y.Z versions.
"""


def _deb(*versions: str) -> str:
    return "".join(
        f"pi-stomp ({v}) trixie; urgency=medium\n\n  [ Added ]\n  * First.\n\n -- A <a@b.c>  Thu, 01 Jan 2026 00:00:00 +0000\n\n"
        for v in versions
    )


class Repo:
    def __init__(self, root: Path):
        self.root = root
        (root / "debian").mkdir()
        self.git("init", "-q", "-b", "main")
        (root / "CHANGELOG.md").write_text(MD)
        (root / "pyproject.toml").write_text('[project]\nname = "pi-stomp"\nversion = "1.0.0"\n')
        (root / "uv.lock").write_text('[[package]]\nname = "pi-stomp"\nversion = "1.0.0"\n')
        self.deb.write_text(_deb("1.0.0-0", "0.9-18"))
        self.commit()
        self.git("branch", "hotfix")

    @property
    def deb(self) -> Path:
        return self.root / "debian" / "changelog"

    def git(self, *argv: str) -> None:
        identity = ("-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
        subprocess.run(["git", "-C", str(self.root), *identity, *argv], check=True, capture_output=True)

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def versions(self) -> list[str]:
        return [e.version for e in release.parse_debian_changelog(self.deb.read_text())]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "CHANGELOG_MD", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(release, "DEBIAN_CHANGELOG", tmp_path / "debian" / "changelog")
    monkeypatch.setattr(release, "PYPROJECT", tmp_path / "pyproject.toml")
    monkeypatch.setattr(release, "UV_LOCK", tmp_path / "uv.lock")
    return Repo(tmp_path)


def _hotfix_revision(repo: Repo) -> None:
    repo.git("switch", "-q", "hotfix")
    release.revision("Fix.")
    repo.commit()
    repo.git("switch", "-q", "main")


def test_ported_revision_goes_below_the_prerelease(repo: Repo):
    _hotfix_revision(repo)
    release.cut("1.1.0", pre=True)

    assert release.port("hotfix") == (["1.0.0-1"], False)
    assert repo.versions() == ["1.1.0-0~pre1", "1.0.0-1", "1.0.0-0", "0.9-18"]
    assert release.check() == []

    before = repo.deb.read_text()
    assert release.port("hotfix") == ([], False)
    assert repo.deb.read_text() == before


def test_port_says_when_the_hotfix_becomes_the_top_entry(repo: Repo):
    _hotfix_revision(repo)
    assert release.port("hotfix") == (["1.0.0-1"], True)


def test_ported_version_brings_its_notes_and_needs_its_tag(repo: Repo):
    repo.git("switch", "-q", "hotfix")
    release.cut("1.0.1", pre=False)
    repo.commit()
    repo.git("switch", "-q", "main")
    release.cut("1.1.0", pre=True)

    before = repo.deb.read_text()
    with pytest.raises(release.ReleaseError, match="no tag v1.0.1"):
        release.port("hotfix")
    assert repo.deb.read_text() == before

    repo.git("tag", "v1.0.1", "hotfix")
    assert release.port("hotfix") == (["1.0.1-0"], False)
    assert repo.versions()[:2] == ["1.1.0-0~pre1", "1.0.1-0"]
    names = [s.name for s in release.parse_changelog_md((repo.root / "CHANGELOG.md").read_text())]
    assert names == ["Unreleased", "v1.0.1", "v1.0.0", "v0.9"]
    assert release.check() == []


@pytest.mark.parametrize("versions", [("1.0.0-0", "1.1.0-0~pre1"), ("1.0.0-0", "1.0.0-0")])
def test_check_rejects_entries_out_of_order(repo: Repo, versions: tuple[str, ...]):
    repo.deb.write_text(_deb(*versions))
    assert any("newest goes first" in e for e in release.check())
