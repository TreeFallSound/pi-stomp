from common.parameter import Parameter, PortInfo, Symbol
from common.parameter_editing import EditContext
from modalapi.plugin import Plugin
from modalapi.plugin_customization import PluginCustomization
from plugins.parameter_labels import ParameterLabels
from uilib.config import Config
from uilib.misc import get_text_size
from uilib.parameterdialog import Parameterdialog


def test_metadata_name_and_override():
    port = Parameter(PortInfo(name="Distortion level", shortName="Distortion le", symbol="q_p"), 0.5, None)
    plugin = Plugin("test", {port.symbol: port}, None)
    assert plugin.parameter_label(port.symbol) == "Distortion level"
    plugin.customization = PluginCustomization(param_labels={port.symbol: "Drive"})
    assert plugin.parameter_label(port.symbol) == "Drive"


def test_pixel_boundaries():
    font = Config().get_font("arc_label")
    symbol = Symbol("freq")
    labels = ParameterLabels("Test", {symbol: "Frequency"})
    width = get_text_size("FREQUENCY", font)[0]
    assert labels.fit(symbol, font, width, uppercase=True) == "FREQUENCY"
    assert labels.fit(symbol, font, width - 1, uppercase=True) == "FREQ"
    assert labels.fit(symbol, font, 0) == ""
    assert labels.fit(symbol, font, 20, uppercase=True).count("…") == 1


def test_tweak_title_keeps_full_metadata_name():
    port = Parameter(
        PortInfo(name="Chorus global depth", shortName="Chorus global de", symbol="depth"), 0.5, None, "synth"
    )
    context = EditContext(port, lambda *_: None)
    assert Parameterdialog.title_for(context) == "synth:Chorus global depth"
