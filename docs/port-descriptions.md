# Port descriptions

LV2 fixes a port's name, range and choices when the plugin is built. A plugin whose controls depend on the file it has loaded can describe them while it runs, and pi-Stomp shows the description in place of the LV2 metadata.

Declare this property as writable, so that mod-ui keeps its value and replays it when a pedal connects:

```turtle
<https://github.com/TreeFallSound/pi-stomp/ns#portDescriptions>
	a lv2:Parameter;
	rdfs:label "Port Descriptions";
	rdfs:range atom:String.

<your-plugin> patch:writable <https://github.com/TreeFallSound/pi-stomp/ns#portDescriptions>.
```

Send it as a `patch:Set` from the notify port, when the controls change and in reply to a `patch:Get`. The value is a JSON object keyed by port symbol:

```json
{
  "control_1": {"name": "Gain", "min": 0, "max": 10},
  "control_2": {"name": "Bright", "positions": ["Off", "On"]},
  "control_3": null
}
```

| Value | Meaning |
| --- | --- |
| `name` | Replaces the port's name. |
| `min`, `max` | The numbers a player reads at the two ends of the port's range. Give both. |
| `positions` | The port is a switch. The positions are spread evenly over the port's range, first at the minimum. |
| `null` | The loaded file has no such control. It is hidden, and hardware assigned to it does nothing. |
| A port left out | It is shown as its LV2 metadata says. |

Each message replaces the one before it. An unreadable message is ignored.

Only the presentation changes: port values, MIDI, snapshots and saved boards keep the port's own range. `null` for every model control is the right message when no file is loaded.
