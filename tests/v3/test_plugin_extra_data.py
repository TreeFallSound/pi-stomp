"""Unit tests for the per-plugin TTL parsers registered as `extra_data_fn`.

These exercise the pure `ttl -> PluginExtraData` path: each plugin just
regexes a TTL string. The I/O (path resolution, file read) lives in the
registry's `lookup` and is covered by integration tests.
"""

from __future__ import annotations

from plugins.notes.panel import NotesData, _parse_notes, _patch_notes


# ── Notes ───────────────────────────────────────────────────────────────────


def test_notes_parser_extracts_text() -> None:
    ttl = '<file://plugin> <http://open-music-kontrollers.ch/lv2/notes#text> """line one\nline two""" .\n'
    assert _parse_notes(ttl) == NotesData(text="line one\nline two")


def test_notes_parser_returns_none_when_no_text_triple() -> None:
    assert _parse_notes("<file://plugin> a <http://example.com/Notes> .\n") is None


def test_notes_parser_returns_none_for_empty_ttl() -> None:
    assert _parse_notes("") is None


def test_notes_parser_accepts_single_line_short_quotes() -> None:
    # Turtle only long-quotes when it has to; mod-ui writes one-liners plain.
    ttl = '<file://plugin> <http://open-music-kontrollers.ch/lv2/notes#text> "Abc123" .\n'
    assert _parse_notes(ttl) == NotesData(text="Abc123")


def test_notes_parser_unescapes_short_quoted_text() -> None:
    ttl = r'<x> <http://open-music-kontrollers.ch/lv2/notes#text> "say \"hi\"\nbye" .' + "\n"
    assert _parse_notes(ttl) == NotesData(text='say "hi"\nbye')


# ── patch_set parsers ─────────────────────────────────────────────────────────


def test_notes_patch_parser_takes_text_verbatim() -> None:
    # Wire values are unquoted already — no Turtle escaping to undo.
    assert _patch_notes("http://open-music-kontrollers.ch/lv2/notes#text", "Abc123") == NotesData(
        text="Abc123"
    )


def test_notes_patch_parser_ignores_other_properties() -> None:
    assert _patch_notes("http://open-music-kontrollers.ch/lv2/notes#fontHeight", "25") is None
