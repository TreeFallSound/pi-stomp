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

/* Publishes the peak of every period on both capture ports. */

#include "client.h"
#include "input_peak.h"
#include "pair_ring.h"

static jack_port_t *in_1, *in_2;
static float offset_1, offset_2;
static float sample_rate;

static int process(jack_nframes_t frames, void *ring)
{
    pair_ring_push(ring, input_peak(jack_port_get_buffer(in_1, frames), frames, sample_rate, &offset_1),
                   input_peak(jack_port_get_buffer(in_2, frames), frames, sample_rate, &offset_2));
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2)
        usage("inputmeter <shm_name>");
    jack_client_t *client =
        open_client("pistomp-inputmeter", process, attach_frame(argv[1], sizeof(struct pair_frame)));
    in_1 = add_port(client, "in_1", JackPortIsInput);
    in_2 = add_port(client, "in_2", JackPortIsInput);
    sample_rate = jack_get_sample_rate(client);
    activate(client);
    connect_ports(client, "system:capture_1", jack_port_name(in_1));
    connect_ports(client, "system:capture_2", jack_port_name(in_2));
    wait_for_stop();
    jack_client_close(client);
    return 0;
}
