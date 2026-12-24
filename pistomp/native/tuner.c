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

/* Publishes the pitch of one capture port. */

#include "client.h"
#include "pitch.h"
#include "tuner_frame.h"

#include <poll.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define RING 16384 /* a power of two, with room for audio to arrive while we copy a frame out */
_Static_assert(RING >= 2 * PITCH_FRAME, "no slack in the ring");

static jack_port_t *in;
static float ring[RING];
static _Atomic uint64_t written;
static struct pitch pitch;

static int process(jack_nframes_t frames, void *arg)
{
    (void)arg;
    const float *samples = jack_port_get_buffer(in, frames);
    uint64_t at = atomic_load_explicit(&written, memory_order_relaxed);
    for (jack_nframes_t i = 0; i < frames; i++)
        ring[(at + i) % RING] = samples[i];
    atomic_store_explicit(&written, at + frames, memory_order_release);
    return 0;
}

/* False if there is too little audio yet, or the callback overtook us. */
static int latest(float *frame)
{
    uint64_t end = atomic_load_explicit(&written, memory_order_acquire);
    if (end < PITCH_FRAME)
        return 0;
    for (int i = 0; i < PITCH_FRAME; i++)
        frame[i] = ring[(end - PITCH_FRAME + i) % RING];
    atomic_thread_fence(memory_order_acquire);
    return atomic_load_explicit(&written, memory_order_relaxed) - end <= RING - PITCH_FRAME;
}

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void publish(struct tuner_frame *out, float hz, double ts)
{
    uint32_t seq = atomic_load_explicit(&out->seq, memory_order_relaxed);
    atomic_store_explicit(&out->seq, seq + 1, memory_order_relaxed);
    atomic_thread_fence(memory_order_release);
    atomic_store_explicit(&out->hz, hz, memory_order_relaxed);
    atomic_store_explicit(&out->ts, ts, memory_order_relaxed);
    atomic_store_explicit(&out->seq, seq + 2, memory_order_release);
}

/* Waits for the next turn. False on "stop" or EOF. */
static int keep_going(double until)
{
    double left = until - now();
    struct pollfd input = {.fd = STDIN_FILENO, .events = POLLIN};
    return poll(&input, 1, left > 0.0 ? (int)(left * 1000.0) : 0) == 0;
}

int main(int argc, char **argv)
{
    if (argc != 3)
        usage("tuner <shm_name> <capture_port>");
    struct tuner_frame *out = attach_frame(argv[1], sizeof *out);
    jack_client_t *client = open_client("pistomp-tuner", process, NULL);
    pitch_init(&pitch, jack_get_sample_rate(client));
    in = add_port(client, "in", JackPortIsInput);
    activate(client);
    connect_ports(client, argv[2], jack_port_name(in));

    static float frame[PITCH_FRAME];
    double turn, ts = 0.0;
    do {
        turn = now();
        uint32_t before = pitch.estimates;
        if (latest(frame))
            pitch_update(&pitch, frame);
        if (pitch.estimates != before)
            ts = turn;
        publish(out, pitch.hz, ts);
    } while (keep_going(turn + 1.0 / PITCH_RATE_HZ));
    jack_client_close(client);
    return 0;
}
