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

/* Adds a click to system:playback, in time with the JACK transport.
 *
 * stdin takes one command per line: enable, disable, level DB, stop. While disabled
 * the client is not active, so JACK does not schedule it; it stays open because
 * opening is the slow part of starting. */

#include "client.h"
#include "click.h"

#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static jack_client_t *client;
static jack_port_t *left, *right;
static struct click click;
static _Atomic float gain;

static int process(jack_nframes_t frames, void *arg)
{
    (void)arg;
    jack_position_t pos;
    int rolling = jack_transport_query(client, &pos) == JackTransportRolling && (pos.valid & JackPositionBBT);
    struct transport at = {.rolling = rolling};
    if (rolling)
        at = (struct transport){
            .rolling = 1,
            .frame = pos.frame,
            .bar = pos.bar,
            .beat = pos.beat,
            .tick = pos.tick,
            .ticks_per_beat = pos.ticks_per_beat,
            .beats_per_bar = pos.beats_per_bar,
            .beats_per_minute = pos.beats_per_minute,
        };
    float *out = jack_port_get_buffer(left, frames);
    click_render(&click, &at, atomic_load_explicit(&gain, memory_order_relaxed), out, (int)frames);
    memcpy(jack_port_get_buffer(right, frames), out, frames * sizeof *out);
    return 0;
}

static void set_level(const char *db)
{
    atomic_store_explicit(&gain, powf(10.0f, strtof(db, NULL) / 20.0f), memory_order_relaxed);
}

static void enable(void)
{
    click_reset(&click);
    activate(client);
    connect_ports(client, jack_port_name(left), "system:playback_1");
    connect_ports(client, jack_port_name(right), "system:playback_2");
}

int main(int argc, char **argv)
{
    if (argc != 3)
        usage("metronome <enabled|disabled> <level_db>");
    client = open_client("pistomp-metronome", process, NULL);
    left = add_port(client, "out_L", JackPortIsOutput);
    right = add_port(client, "out_R", JackPortIsOutput);
    if (click_init(&click, jack_get_sample_rate(client)))
        return 1;
    set_level(argv[2]);

    int enabled = strcmp(argv[1], "enabled") == 0;
    if (enabled)
        enable();

    char line[64];
    while (fgets(line, sizeof line, stdin) && strcmp(line, "stop\n") != 0) {
        if (strcmp(line, "enable\n") == 0 && !enabled) {
            enable();
            enabled = 1;
        } else if (strcmp(line, "disable\n") == 0 && enabled) {
            jack_deactivate(client);
            enabled = 0;
        } else if (strncmp(line, "level ", 6) == 0) {
            set_level(line + 6);
        }
    }
    jack_client_close(client);
    return 0;
}
