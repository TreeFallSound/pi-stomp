from common.parameter import Symbol
from plugins.parameter_labels import ParameterLabels
from uilib.config import Config
from uilib.misc import get_text_size


def labels(names: list[str], plugin="Effect", symbols=None, width=72, uppercase=True):
    font = Config().get_font("arc_label" if uppercase else "default")
    ports = {Symbol(s): n for s, n in zip(symbols or names, names, strict=True)}
    resolver = ParameterLabels(plugin, ports)
    result = [resolver.fit(symbol, font, width, uppercase=uppercase) for symbol in ports]
    assert all(get_text_size(text, font)[0] <= width for text in result)
    return result


def test_qualifier_depends_on_unpinned_controls():
    assert labels(["Envelope attack", "Envelope release"]) == ["ATTACK", "RELEASE"]
    assert labels(["Envelope attack", "Amp attack"])[0] != "ATTACK"
    assert labels(["Input Gain", "Output Gain", "Input"])[0] != "INPUT"


def test_repeated_roles_keep_band_and_unit():
    assert labels(["Gain", "Low Gain", "LoMid Gain", "HiMid Gain", "High Gain"]) == [
        "GAIN",
        "LOW",
        "LOMID",
        "HIMID",
        "HIGH",
    ]
    assert labels(["Distance (mm)", "Distance (cm)", "Distance (m)"]) == ["DIST MM", "DIST CM", "DIST M"]
    for hz in (150, 255, 360, 465):
        assert str(hz) in labels([f"Level of band {hz} Hz"])[0]


def test_duplicate_metadata_can_use_symbol():
    assert labels(["Gain"] * 4, symbols=["LGAIN", "M1GAIN", "M2GAIN", "HGAIN"]) == [
        "L GAIN",
        "M1 GAIN",
        "M2 GAIN",
        "H GAIN",
    ]
    assert labels(["Tempo", "Tempo"], symbols=["TEMPO1", "TEMPO2"]) == ["TEMPO 1", "TEMPO 2"]


def test_plugin_context_and_width():
    names = ["Chorus global depth", "Chorus depth 1", "Master Gain"]
    assert labels(names, "String machine chorus")[0] == "DEPTH ALL"
    assert labels(names, "String machine")[0] == "CHORUS"
    assert labels(names, "String machine", width=200)[0] == "CHORUS GLOBAL DEPTH"


def test_compound_controls_replacing_unused_dials():
    assert labels(["cutoff", "resonance", "filtertype", "lfointensity"], "Tal-Filter") == [
        "CUTOFF",
        "RES",
        "TYPE",
        "LFO AMT",
    ]
    assert labels(["inputdrive", "delaytime", "delaytimesync", "delaytwice_l", "delaytwice_r"]) == [
        "IN DRIVE",
        "DLY TIME",
        "DLY SYNC",
        "DLY 2X L",
        "DLY 2X R",
    ]


def test_list_rows_retain_band_information():
    rows = labels(["Frequency"] * 3, "Shuffle", ["LFREQ", "M1FREQ", "HFREQ"], 168, False)
    assert rows == ["L Frequency", "M1 Frequency", "H Frequency"]


def test_stereo_pairs_and_distinct_haas_controls():
    names = ["L Delay", "Right Haas Delay", "Left Feedback", "Right Haas Feedback"]
    rows = labels(names, "Echo", width=168, uppercase=False)
    assert rows == ["L Delay", "R Delay", "L Feedback", "R Feedback"]
    assert labels(names + ["Right Delay"], width=200)[1] == "RIGHT HAAS DELAY"
