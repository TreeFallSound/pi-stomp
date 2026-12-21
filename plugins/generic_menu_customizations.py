# SPDX-License-Identifier: AGPL-3.0-or-later

"""Small display-only corrections for generic plugin menus."""

NAMES = {
    "http://moddevices.com/plugins/mod-devel/System-Compressor": {"COMP_MODE": "Mode"},
    "http://guitarix.sourceforge.net/plugins/gx_digital_delay_#_digital_delay_": {
        "BPM": "BPM",
        "FEEDBACK": "Feedback",
        "GAIN": "Gain",
        "HIGHPASS": "Highpass",
        "HOWPASS": "Lowpass",
        "LEVEL": "Level",
        "MODE": "Mode",
        "NOTES": "Notes",
    },
    "http://moddevices.com/plugins/tap/echo": {
        "ldelay": "L Delay",
        "rhaasdelay": "R Delay",
        "lfeedback": "L Feedback",
        "rhaasfeedback": "R Feedback",
        "lecholevel": "L Echo",
        "recholevel": "R Echo",
    },
    "http://gareus.org/oss/lv2/balance": {
        "trim": "Trim",
        "balance": "Balance",
        "phaseL": "Invert left",
        "phaseR": "Invert right",
        "delayLeft": "Delay left",
        "delayRight": "Delay right",
        "monoswap": "Channels",
    },
    "http://rakarrack.sourceforge.net/effects.html#delm": {
        "PAN1": "Pan 1",
        "PAN2": "Pan 2",
        "DEL1": "Division 1",
        "DEL2": "Division 2",
        "FB1": "Feedback 1",
        "FB2": "Feedback 2",
        "GAIN1": "Gain 1",
        "GAIN2": "Gain 2",
        "LRCr": "L/R cross",
    },
    "http://jpcima.sdf1.org/lv2/string-machine": {
        "env_attack": "Attack",
        "env_release": "Release",
        "cho_depth": "Chorus",
        "master_gain": "Level",
        "osc_detune": "Detune",
        "osc_pwm_depth": "PWM depth",
        "osc_pwm_frequency": "PWM rate",
        "osc_hp_cutoff_upper": "HP cutoff 4′",
        "osc_hp_cutoff_lower": "HP cutoff 8′",
        "flt_lp_cutoff_upper": "Filter LP 4′",
        "flt_hp_cutoff_upper": "Filter HP 4′",
        "flt_lp_cutoff_lower": "Filter LP 8′",
        "flt_hp_cutoff_lower": "Filter HP 8′",
        "flt_hs_cutoff_eq": "Filter HS 4′",
        "flt_hs_boost_eq": "HS boost 4′",
    },
}

PINS = {
    "http://moddevices.com/plugins/mod-devel/LowPassFilter": ("Freq", "Order"),
    "http://moddevices.com/plugins/mod-devel/HighPassFilter": ("Freq", "Order"),
    "http://gareus.org/oss/lv2/balance": ("trim", "balance"),
    "http://moddevices.com/plugins/tap/echo": ("ldelay", "rhaasdelay", "lecholevel", "recholevel"),
    "http://jpcima.sdf1.org/lv2/string-machine": ("env_attack", "env_release", "cho_depth", "master_gain"),
}

DEGRADE = "http://moddevices.com/plugins/mda/Degrade"


def frequency_display(value: float) -> tuple[str, str]:
    if abs(value) >= 1000:
        return f"{value / 1000:.1f}", "kHz"
    return f"{value:.1f}".rstrip("0").rstrip("."), "Hz"
