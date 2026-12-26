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

/* Publishes the RMS of every period at a compressor's input and output. */

#include "client.h"
#include "pair_ring.h"

static jack_port_t *comp_in, *comp_out;

static int process(jack_nframes_t frames, void *ring)
{
    pair_ring_push(ring, rms(jack_port_get_buffer(comp_in, frames), frames),
                   rms(jack_port_get_buffer(comp_out, frames), frames));
    return 0;
}

/* JACK connects output to input only, so for an input port, tap whatever feeds it. */
static void tap(jack_client_t *client, const char *name, jack_port_t *into)
{
    const jack_port_t *port = jack_port_by_name(client, name);
    const char **feeds = NULL;
    if (port && (jack_port_flags(port) & JackPortIsInput))
        feeds = jack_port_get_all_connections(client, port);
    connect_ports(client, feeds ? feeds[0] : name, jack_port_name(into));
    jack_free(feeds);
}

int main(int argc, char **argv)
{
    if (argc != 4)
        usage("compmeter <shm_name> <in_port> <out_port>");
    jack_client_t *client =
        open_client("pistomp-compmeter", process, attach_frame(argv[1], sizeof(struct pair_frame)));
    comp_in = add_port(client, "comp_in", JackPortIsInput);
    comp_out = add_port(client, "comp_out", JackPortIsInput);
    activate(client);
    tap(client, argv[2], comp_in);
    tap(client, argv[3], comp_out);
    wait_for_stop();
    jack_client_close(client);
    return 0;
}
