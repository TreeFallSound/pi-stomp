import logging

from modalapi.patch_names import load_patch_names, parse_reabank


def test_reads_the_first_bank():
    text = """
// Source Audio C4 Synth
Bank 0 0 C4
0 [EXP] Surge XT E-Bass
1  BladeRunnerBrass

64 Pad // wide
Bank 0 1 Other
1 Not this one
"""
    assert parse_reabank(text, "c4") == {0: "[EXP] Surge XT E-Bass", 1: "BladeRunnerBrass", 64: "Pad // wide"}


def test_bad_lines_are_skipped_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        names = parse_reabank("Bank 0 0 C4\nhello\n5\n128 Too high\n-1 Too low\n2 Good\n", "c4")
    assert names == {2: "Good"}
    assert len(caplog.records) == 4


def test_last_of_two_names_for_one_number_wins():
    assert parse_reabank("Bank 0 0 C4\n2 Old\n2 New\n", "c4") == {2: "New"}


def test_windows_file_with_bom_and_bad_bytes(tmp_path):
    path = tmp_path / "c4.reabank"
    path.write_bytes(b"\xef\xbb\xbfBank 0 0 C4\r\n0 Caf\xe9\r\n")
    assert load_patch_names(path) == {0: "Caf\ufffd"}


def test_missing_or_empty_file_gives_no_names(tmp_path, caplog):
    empty = tmp_path / "empty.reabank"
    empty.write_text("")
    with caplog.at_level(logging.WARNING):
        assert load_patch_names(tmp_path / "missing.reabank") == {}
        assert load_patch_names(empty) == {}
    assert len(caplog.records) == 2
