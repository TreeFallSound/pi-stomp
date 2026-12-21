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

"""Explicit pinned-param customizations for plugins whose LV2 port order
doesn't put the most useful controls in the first 4 slots."""

from __future__ import annotations

from common.parameter import Symbol
from modalapi.plugin_customization import PinnedParam
from plugins.customization import PluginCustomization, register
from plugins.mixer.panel import MixerPanel

COLLISION_DRIVE_URI = "https://github.com/brummer10/CollisionDrive"
CAPS_AMPVTS_URI = "http://moddevices.com/plugins/caps/AmpVTS"
BOLLIEDELAY_URI = "https://ca9.eu/lv2/bolliedelay"
BOLLIEDELAYXT_URI = "https://ca9.eu/lv2/bolliedelayxt"
TAP_DYNAMICS_URI = "http://moddevices.com/plugins/tap/dynamics"
TAP_DYNAMICS_ST_URI = "http://moddevices.com/plugins/tap/dynamics-st"
MOD_MIXER_URI = "http://moddevices.com/plugins/mod-devel/mixer"
MOD_MIXER_STEREO_URI = "http://moddevices.com/plugins/mod-devel/mixer-stereo"
TAP_CHORUSFLANGER_URI = "http://moddevices.com/plugins/tap/chorusflanger"
GX_AMP_URI = "http://guitarix.sourceforge.net/plugins/gx_amp#GUITARIX"
GX_AMP_ST_URI = "http://guitarix.sourceforge.net/plugins/gx_amp_stereo#GUITARIX_ST"
KUIZA_URI = "http://www.openavproductions.com/artyfx#kuiza"
VALVE_URI = "http://plugin.org.uk/swh-plugins/valve"
RKR_MUSICAL_DELAY_URI = "http://rakarrack.sourceforge.net/effects.html#delm"
STRING_MACHINE_URI = "http://jpcima.sdf1.org/lv2/string-machine"
MDA_EPIANO_URI = "http://moddevices.com/plugins/mda/EPiano"
MDA_DEGRADE_URI = "http://moddevices.com/plugins/mda/Degrade"


def _labels(names: dict[str, str]) -> dict[Symbol, str]:
    return {Symbol(symbol): label for symbol, label in names.items()}


def _frequency(value: float) -> tuple[str, str]:
    if abs(value) >= 1000:
        return f"{value / 1000:.1f}", "kHz"
    return f"{value:.1f}".rstrip("0").rstrip("."), "Hz"


def _unitless(value: float) -> tuple[str, str]:
    return f"{value:.1f}".rstrip("0").rstrip("."), ""


def _beat(label: str) -> str:
    return label if label == "0" else label + " beat"


def _channels(label: str) -> str:
    return {
        "L->L, R->R (Straight)": "Straight",
        "L->L, L->R (Left Channel Mono)": "Left mono",
        "R->R, R->L (Right Channel Mono)": "Right mono",
        "L->R, R->L (Swap Channels)": "Swap L/R",
        "Downmix to Mono": "Mono mix",
    }.get(label, label)


GX_DELAY_LABELS = _labels(
    {
        "BPM": "BPM",
        "FEEDBACK": "Feedback",
        "GAIN": "Gain",
        "HIGHPASS": "Highpass",
        "HOWPASS": "Lowpass",
        "LEVEL": "Level",
        "MODE": "Mode",
        "NOTES": "Notes",
    }
)

ECHO_LABELS = _labels(
    {
        "ldelay": "L Delay",
        "rhaasdelay": "R Delay",
        "lfeedback": "L Feedback",
        "rhaasfeedback": "R Feedback",
        "lecholevel": "L Echo",
        "recholevel": "R Echo",
    }
)

BALANCE_LABELS = _labels(
    {
        "trim": "Trim",
        "balance": "Balance",
        "phaseL": "Invert left",
        "phaseR": "Invert right",
        "delayLeft": "Delay left",
        "delayRight": "Delay right",
        "monoswap": "Channels",
    }
)

MUSICAL_LABELS = _labels(
    {
        "PAN1": "Pan 1",
        "PAN2": "Pan 2",
        "DEL1": "Division 1",
        "DEL2": "Division 2",
        "FB1": "Feedback 1",
        "FB2": "Feedback 2",
        "GAIN1": "Gain 1",
        "GAIN2": "Gain 2",
        "LRCr": "L/R cross",
    }
)

STRING_LABELS = _labels(
    {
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
    }
)


register(
    COLLISION_DRIVE_URI,
    customization=PluginCustomization(
        display_name="Collision Drive",
        pinned_params=(
            PinnedParam(Symbol("DRIVE"), "Drive"),
            PinnedParam(Symbol("LEVEL"), "Level"),
            PinnedParam(Symbol("BRIGHT"), "Bright"),
            PinnedParam(Symbol("GATE"), "Gate"),
        ),
    ),
)

register(
    CAPS_AMPVTS_URI,
    customization=PluginCustomization(
        display_name="C* AmpVTS",
        pinned_params=(
            PinnedParam(Symbol("gain"), "Gain"),
            PinnedParam(Symbol("bass"), "Bass"),
            PinnedParam(Symbol("mid"), "Mid"),
            PinnedParam(Symbol("treble"), "Treble"),
        ),
    ),
)

register(
    BOLLIEDELAY_URI,
    customization=PluginCustomization(
        display_name="BollieDelay",
        pinned_params=(
            PinnedParam(Symbol("mix"), "Mix"),
            PinnedParam(Symbol("feedback"), "Feedback"),
            PinnedParam(Symbol("crossf"), "Crossfeed"),
            PinnedParam(Symbol("tempo_mode"), "Tempo"),
        ),
    ),
)

register(
    BOLLIEDELAYXT_URI,
    customization=PluginCustomization(
        display_name="BollieDelay XT",
        pinned_params=(
            PinnedParam(Symbol("CP_FB"), "Feedback"),
            PinnedParam(Symbol("CP_CF"), "Crossfeed"),
            PinnedParam(Symbol("CP_GAIN_DRY"), "Dry"),
            PinnedParam(Symbol("CP_GAIN_WET"), "Wet"),
        ),
    ),
)

register(
    TAP_DYNAMICS_URI,
    TAP_DYNAMICS_ST_URI,
    customization=PluginCustomization(
        display_name="TAP Dynamics",
        pinned_params=(
            PinnedParam(Symbol("attack"), "Attack"),
            PinnedParam(Symbol("release"), "Release"),
            PinnedParam(Symbol("offset"), "Offset"),
            PinnedParam(Symbol("makeup"), "Makeup"),
        ),
    ),
)

register(
    MOD_MIXER_URI,
    MOD_MIXER_STEREO_URI,
    customization=PluginCustomization(
        display_name="Mixer",
        panel_cls=MixerPanel,
        pinned_params=(
            PinnedParam(Symbol("Volume1"), "Ch 1"),
            PinnedParam(Symbol("Volume2"), "Ch 2"),
            PinnedParam(Symbol("Volume3"), "Ch 3"),
            PinnedParam(Symbol("Volume4"), "Ch 4"),
        ),
    ),
)

register(
    TAP_CHORUSFLANGER_URI,
    customization=PluginCustomization(
        display_name="TAP Chorus/Flanger",
        pinned_params=(
            PinnedParam(Symbol("Frequency"), "Rate"),
            PinnedParam(Symbol("Depth"), "Depth"),
            PinnedParam(Symbol("Delay"), "Delay"),
            PinnedParam(Symbol("Contour"), "Contour"),
        ),
    ),
)

register(
    GX_AMP_URI,
    GX_AMP_ST_URI,
    customization=PluginCustomization(
        display_name="Gx Amp",
        pinned_params=(
            PinnedParam(Symbol("PreGain"), "PreGain"),
            PinnedParam(Symbol("Drive"), "Drive"),
            PinnedParam(Symbol("MasterGain"), "Master"),
            PinnedParam(Symbol("Presence"), "Presence"),
        ),
    ),
)

register(
    VALVE_URI,
    customization=PluginCustomization(
        display_name="Valve",
        pinned_params=(
            PinnedParam(Symbol("q_p"), "Drive"),
            PinnedParam(Symbol("dist_p"), "Character"),
        ),
    ),
)

register(
    KUIZA_URI,
    customization=PluginCustomization(
        display_name="Kuiza",
        pinned_params=(
            PinnedParam(Symbol("Low"), "Low"),
            PinnedParam(Symbol("Lo_Mid"), "LoMid"),
            PinnedParam(Symbol("Hi_Mid"), "HiMid"),
            PinnedParam(Symbol("High"), "High"),
        ),
    ),
)

register(
    RKR_MUSICAL_DELAY_URI,
    customization=PluginCustomization(
        display_name="Musical Delay",
        param_labels=MUSICAL_LABELS,
        param_choice_fns={Symbol(s): _beat for s in ("DEL1", "DEL2", "OFFS")},
        pinned_params=(
            PinnedParam(Symbol("TEMPO"), "Tempo"),
            PinnedParam(Symbol("WETDRY"), "Mix"),
            PinnedParam(Symbol("DEL1"), "Time1"),
            PinnedParam(Symbol("DEL2"), "Time2"),
            PinnedParam(Symbol("LRCr"), "L/R cross"),
            PinnedParam(Symbol("DAMP"), "Damping"),
        ),
    ),
)

register(
    STRING_MACHINE_URI,
    customization=PluginCustomization(
        display_name="String Machine",
        param_labels=STRING_LABELS,
        pinned_params=(
            PinnedParam(Symbol("env_attack"), "Attack"),
            PinnedParam(Symbol("env_release"), "Release"),
            PinnedParam(Symbol("cho_depth"), "Chorus"),
            PinnedParam(Symbol("master_gain"), "Level"),
        ),
    ),
)

register(
    MDA_EPIANO_URI,
    customization=PluginCustomization(
        display_name="ePiano",
        pinned_params=(
            PinnedParam(Symbol("env_decay"), "Decay"),
            PinnedParam(Symbol("env_release"), "Release"),
            PinnedParam(Symbol("hardness"), "Hardness"),
            PinnedParam(Symbol("modulation"), "Mod"),
        ),
    ),
)

register(
    MDA_DEGRADE_URI,
    customization=PluginCustomization(
        display_name="Degrade",
        param_display_fns={Symbol("rate"): _frequency, Symbol("post_filt"): _frequency, Symbol("non_lin"): _unitless},
        pinned_params=(
            PinnedParam(Symbol("quant"), "Quant"),
            PinnedParam(Symbol("rate"), "Rate"),
            PinnedParam(Symbol("headroom"), "Headroom"),
            PinnedParam(Symbol("post_filt"), "Post"),
        ),
    ),
)

register(
    "http://guitarix.sourceforge.net/plugins/gx_digital_delay_#_digital_delay_",
    customization=PluginCustomization(param_labels=GX_DELAY_LABELS),
)

register(
    "http://moddevices.com/plugins/tap/echo",
    customization=PluginCustomization(
        param_labels=ECHO_LABELS,
        pinned_params=tuple(
            PinnedParam(Symbol(s), ECHO_LABELS[Symbol(s)]) for s in ("ldelay", "rhaasdelay", "lecholevel", "recholevel")
        ),
    ),
)

register(
    "http://gareus.org/oss/lv2/balance",
    customization=PluginCustomization(
        param_labels=BALANCE_LABELS,
        param_choice_fns={Symbol("monoswap"): _channels},
        pinned_params=(PinnedParam(Symbol("trim"), "Trim"), PinnedParam(Symbol("balance"), "Balance")),
    ),
)

register(
    "http://moddevices.com/plugins/mod-devel/LowPassFilter",
    "http://moddevices.com/plugins/mod-devel/HighPassFilter",
    customization=PluginCustomization(
        pinned_params=(
            PinnedParam(Symbol("Freq"), "Freq"),
            PinnedParam(Symbol("Order"), "Order", allow_enum=True),
        )
    ),
)
