/* SPDX-License-Identifier: AGPL-3.0-or-later
 *
 * This file is part of pi-stomp.
 *
 * pi-stomp is free software: you can redistribute it and/or modify
 * it under the terms of the GNU Affero General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * pi-stomp is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU Affero General Public License for more details.
 *
 * You should have received a copy of the GNU Affero General Public License
 * along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.
 */

/* Equalizes what the pedalboard plays: runs x42-eq (the LV2 plugin fil4) between mod-monitor and
 * system:playback. It replaces their direct connection, and puts that back on stop, EOF or SIGTERM.
 *
 * stdin takes one command per line: set SYMBOL=VALUE, mute, unmute, stop. */

#include "client.h"

#include <lilv/lilv.h>
#include <lv2/atom/atom.h>
#include <lv2/urid/urid.h>

#include <math.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <unistd.h>

#define PLUGIN_URI "http://gareus.org/oss/lv2/fil4#stereo"
#define CHANNELS 2
#define MAX_PORTS 64
/* When `enable` changes, the plugin crossfades over 16 blocks of at most 48 frames. */
#define FADE_FRAMES (16 * 48)

static const char *const sources[CHANNELS] = {"mod-monitor:out_1", "mod-monitor:out_2"};
static const char *const sinks[CHANNELS] = {"system:playback_1", "system:playback_2"};
static const char *const in_symbols[CHANNELS] = {"inL", "inR"};
static const char *const out_symbols[CHANNELS] = {"outL", "outR"};

struct control {
    const char *symbol; /* NULL if the port is not a control input */
    float min, max;
    _Atomic float wanted;
    float value; /* what the plugin reads; only process() writes it */
};

static jack_client_t *client;
static jack_port_t *in[CHANNELS], *out[CHANNELS];
static jack_port_t *direct[CHANNELS]; /* mod-monitor's output; NULL if this channel can't be equalized */
static LilvInstance *plugin;
static uint32_t port_count, in_ports[CHANNELS], out_ports[CHANNELS];
static struct control controls[MAX_PORTS];
static float control_out; /* the plugin's peak meter, unread */
static _Atomic bool enabled;
static uint32_t enable_port;

static LV2_Atom_Sequence events_in;
static union {
    LV2_Atom_Sequence sequence;
    uint8_t bytes[1 << 17]; /* fil4 complains if this can't hold a period of audio */
} events_out;

static LV2_URID map_uri(LV2_URID_Map_Handle handle, const char *uri)
{
    (void)handle;
    static char *uris[256];
    for (LV2_URID id = 0; id < sizeof uris / sizeof *uris; id++) {
        if (!uris[id])
            uris[id] = strdup(uri);
        if (uris[id] && strcmp(uris[id], uri) == 0)
            return id + 1;
    }
    return 0;
}

static LV2_URID_Map urid_map = {NULL, map_uri};

static void run(jack_nframes_t frames, float *const from[], float *const to[])
{
    for (uint32_t port = 0; port < port_count; port++)
        controls[port].value = atomic_load_explicit(&controls[port].wanted, memory_order_relaxed);
    controls[enable_port].value = atomic_load_explicit(&enabled, memory_order_relaxed);
    for (int c = 0; c < CHANNELS; c++) {
        lilv_instance_connect_port(plugin, in_ports[c], from[c]);
        lilv_instance_connect_port(plugin, out_ports[c], to[c]);
    }
    events_out.sequence.atom.size = sizeof events_out - sizeof(LV2_Atom);
    lilv_instance_run(plugin, frames);
}

static int process(jack_nframes_t frames, void *arg)
{
    (void)arg;
    float *from[CHANNELS], *to[CHANNELS];
    for (int c = 0; c < CHANNELS; c++) {
        from[c] = jack_port_get_buffer(in[c], frames);
        to[c] = jack_port_get_buffer(out[c], frames);
    }
    run(frames, from, to);
    /* JACK makes one connection at a time, so for some periods both paths exist. The answer here holds for
     * the whole period: only one of them is ever heard. */
    for (int c = 0; c < CHANNELS; c++)
        if (direct[c] && jack_port_connected_to(direct[c], sinks[c]) > 0)
            memset(to[c], 0, frames * sizeof *to[c]);
    return 0;
}

static _Noreturn void unusable(const char *bundle, const char *problem)
{
    fprintf(stderr, "pistomp-eq: %s: %s\n", bundle, problem);
    exit(3);
}

static const LilvPlugin *find_plugin(LilvWorld *world, const char *bundle)
{
    char path[1024];
    snprintf(path, sizeof path, "%s/", bundle);
    LilvNode *directory = lilv_new_file_uri(world, NULL, path);
    lilv_world_load_bundle(world, directory);
    lilv_node_free(directory);
    LilvNode *uri = lilv_new_uri(world, PLUGIN_URI);
    const LilvPlugin *found = lilv_plugins_get_by_uri(lilv_world_get_all_plugins(world), uri);
    lilv_node_free(uri);
    if (!found)
        unusable(bundle, "x42-eq is not installed here");
    return found;
}

static uint32_t port_index(LilvWorld *world, const LilvPlugin *description, const char *bundle, const char *symbol)
{
    LilvNode *name = lilv_new_string(world, symbol);
    const LilvPort *port = lilv_plugin_get_port_by_symbol(description, name);
    lilv_node_free(name);
    if (!port)
        unusable(bundle, "this version of x42-eq has different ports");
    return lilv_port_get_index(description, port);
}

static void read_ports(LilvWorld *world, const LilvPlugin *description, const char *bundle)
{
    port_count = lilv_plugin_get_num_ports(description);
    if (port_count > MAX_PORTS)
        unusable(bundle, "this version of x42-eq has too many ports");
    for (int c = 0; c < CHANNELS; c++) {
        in_ports[c] = port_index(world, description, bundle, in_symbols[c]);
        out_ports[c] = port_index(world, description, bundle, out_symbols[c]);
    }
    enable_port = port_index(world, description, bundle, "enable");

    float min[MAX_PORTS], max[MAX_PORTS], normal[MAX_PORTS];
    lilv_plugin_get_port_ranges_float(description, min, max, normal);
    LilvNode *control = lilv_new_uri(world, LV2_CORE__ControlPort);
    LilvNode *input = lilv_new_uri(world, LV2_CORE__InputPort);
    for (uint32_t i = 0; i < port_count; i++) {
        const LilvPort *port = lilv_plugin_get_port_by_index(description, i);
        if (!lilv_port_is_a(description, port, control) || !lilv_port_is_a(description, port, input))
            continue;
        controls[i].symbol = lilv_node_as_string(lilv_port_get_symbol(description, port));
        controls[i].min = min[i];
        controls[i].max = max[i];
        atomic_init(&controls[i].wanted, isnan(normal[i]) ? 0.0f : normal[i]);
    }
    lilv_node_free(control);
    lilv_node_free(input);
}

static void connect_controls(LilvWorld *world, const LilvPlugin *description)
{
    LilvNode *control = lilv_new_uri(world, LV2_CORE__ControlPort);
    LilvNode *input = lilv_new_uri(world, LV2_CORE__InputPort);
    events_in.atom.size = sizeof(LV2_Atom_Sequence_Body);
    events_in.atom.type = map_uri(NULL, LV2_ATOM__Sequence);
    for (uint32_t i = 0; i < port_count; i++) {
        const LilvPort *port = lilv_plugin_get_port_by_index(description, i);
        void *buffer = &events_out;
        if (controls[i].symbol)
            buffer = &controls[i].value;
        else if (lilv_port_is_a(description, port, control))
            buffer = &control_out;
        else if (lilv_port_is_a(description, port, input))
            buffer = &events_in;
        lilv_instance_connect_port(plugin, i, buffer); /* process() replaces the audio ports */
    }
    lilv_node_free(control);
    lilv_node_free(input);
}

/* Takes SYMBOL=VALUE. Anything else leaves the EQ as it was. */
static void set(const char *setting)
{
    const char *equals = strchr(setting, '=');
    if (!equals)
        return;
    size_t length = (size_t)(equals - setting);
    char *end;
    float value = strtof(equals + 1, &end);
    if (end == equals + 1 || !isfinite(value))
        return;
    for (uint32_t i = 0; i < port_count; i++) {
        struct control *control = &controls[i];
        if (!control->symbol || strlen(control->symbol) != length || strncmp(control->symbol, setting, length) != 0)
            continue;
        /* The TTL may leave out a limit, which lilv reports as NaN; fmin and fmax skip those. */
        atomic_store_explicit(&control->wanted, fminf(fmaxf(value, control->min), control->max), memory_order_relaxed);
    }
}

static void set_muted(bool muted)
{
    for (int c = 0; c < CHANNELS; c++)
        if (muted)
            jack_port_disconnect(client, out[c]);
        else if (direct[c])
            connect_ports(client, jack_port_name(out[c]), sinks[c]);
}

/* The plugin glides to its settings from values of its own, which is audible as a dip in the bass. */
static void settle(void)
{
    static float silence[1024], discarded[1024];
    for (jack_nframes_t left = jack_get_sample_rate(client); left >= 1024; left -= 1024)
        run(1024, (float *[]){silence, silence}, (float *[]){discarded, discarded});
}

static void find_direct(void)
{
    for (int c = 0; c < CHANNELS; c++) {
        direct[c] = jack_port_by_name(client, sources[c]);
        if (!direct[c] || !jack_port_by_name(client, sinks[c])) {
            fprintf(stderr, "pistomp-eq: no connection from %s to %s\n", sources[c], sinks[c]);
            direct[c] = NULL;
        }
    }
}

/* If a step fails, the channel keeps its direct connection. */
static void take_over(bool muted)
{
    for (int c = 0; c < CHANNELS; c++)
        if (direct[c] && connect_ports(client, sources[c], jack_port_name(in[c])) &&
            (muted || connect_ports(client, jack_port_name(out[c]), sinks[c])))
            jack_disconnect(client, sources[c], sinks[c]);
    atomic_store(&enabled, true);
}

static void hand_back(bool muted)
{
    atomic_store(&enabled, false);
    jack_nframes_t frames = FADE_FRAMES + 2 * jack_get_buffer_size(client);
    usleep((useconds_t)(1000000ull * frames / jack_get_sample_rate(client)));
    for (int c = 0; c < CHANNELS; c++) {
        if (direct[c] && !muted)
            connect_ports(client, sources[c], sinks[c]);
        jack_port_disconnect(client, out[c]);
    }
}

static void on_signal(int signal)
{
    (void)signal;
}

/* False on EOF or a signal. The signals are blocked except while this waits, so none is missed. */
static bool read_command(char *line, int size, const sigset_t *waiting)
{
    fd_set input;
    FD_ZERO(&input);
    FD_SET(STDIN_FILENO, &input);
    return pselect(STDIN_FILENO + 1, &input, NULL, NULL, NULL, waiting) > 0 && fgets(line, size, stdin);
}

int main(int argc, char **argv)
{
    if (argc < 3)
        usage("eq <fil4.lv2> <mute|unmute> [symbol=value ...]");
    bool muted = strcmp(argv[2], "mute") == 0;

    /* JACK's threads inherit the blocked signals, so only this one handles them. */
    sigset_t blocked, waiting;
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGTERM);
    sigaddset(&blocked, SIGINT);
    sigprocmask(SIG_BLOCK, &blocked, &waiting);
    sigaction(SIGTERM, &(struct sigaction){.sa_handler = on_signal}, NULL);
    sigaction(SIGINT, &(struct sigaction){.sa_handler = on_signal}, NULL);
    setvbuf(stdin, NULL, _IONBF, 0); /* pselect can't see what stdio has buffered */

    LilvWorld *world = lilv_world_new();
    const LilvPlugin *description = find_plugin(world, argv[1]);
    read_ports(world, description, argv[1]);
    for (int i = 3; i < argc; i++)
        set(argv[i]);

    client = open_client("pistomp-eq", process, NULL);
    static const char *const in_names[CHANNELS] = {"in_1", "in_2"}, *const out_names[CHANNELS] = {"out_1", "out_2"};
    for (int c = 0; c < CHANNELS; c++) {
        in[c] = add_port(client, in_names[c], JackPortIsInput);
        out[c] = add_port(client, out_names[c], JackPortIsOutput);
    }
    const LV2_Feature map = {LV2_URID__map, &urid_map};
    plugin = lilv_plugin_instantiate(description, jack_get_sample_rate(client), (const LV2_Feature *[]){&map, NULL});
    if (!plugin)
        unusable(argv[1], "x42-eq cannot start");
    connect_controls(world, description);
    lilv_instance_activate(plugin);
    settle();
    find_direct();
    activate(client);
    take_over(muted);

    char line[64];
    while (read_command(line, sizeof line, &waiting) && strcmp(line, "stop\n") != 0)
        if (strncmp(line, "set ", 4) == 0)
            set(line + 4);
        else if (strcmp(line, "mute\n") == 0 || strcmp(line, "unmute\n") == 0)
            set_muted(muted = line[0] == 'm');
    hand_back(muted);
    jack_client_close(client);
    return 0;
}
