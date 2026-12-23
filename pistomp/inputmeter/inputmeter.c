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

/* Usage: inputmeter <shm_name>
 *
 * Publishes the peak of every period on both capture ports into the parent's
 * shared memory. Exits 0 on a "stop" line on stdin or EOF, 1 if JACK is absent
 * or goes away, 3 on bad arguments. In C because a Python process callback
 * costs about ten times as much DSP load, and this one always runs. */

#include <fcntl.h>
#include <math.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include <jack/jack.h>

#define INPUTS 2
#define SLOTS 1024

/* PeakFrame in ring.py */
struct peak_frame {
    _Atomic uint32_t write_index;
    float peaks[SLOTS][INPUTS];
};
_Static_assert(sizeof(struct peak_frame) == 4 + SLOTS * INPUTS * 4, "layout differs from ring.py");

static const char *const capture_ports[INPUTS] = {"system:capture_1", "system:capture_2"};
static jack_port_t *ports[INPUTS];

static int process(jack_nframes_t frames, void *arg)
{
    struct peak_frame *out = arg;
    uint32_t index = atomic_load_explicit(&out->write_index, memory_order_relaxed);

    for (int k = 0; k < INPUTS; k++) {
        const float *samples = jack_port_get_buffer(ports[k], frames);
        float peak = 0.0f;
        for (jack_nframes_t i = 0; i < frames; i++) {
            float level = fabsf(samples[i]);
            if (level > peak)
                peak = level;
        }
        out->peaks[index % SLOTS][k] = peak;
    }
    atomic_store_explicit(&out->write_index, index + 1, memory_order_release);
    return 0;
}

static void on_shutdown(void *arg)
{
    (void)arg;
    _exit(1); /* main is blocked on stdin; the parent restarts us */
}

static struct peak_frame *attach(const char *name)
{
    char path[256];
    snprintf(path, sizeof path, "/%s", name);
    int fd = shm_open(path, O_RDWR, 0);
    if (fd < 0)
        return NULL;
    void *mem = mmap(NULL, sizeof(struct peak_frame), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    return mem == MAP_FAILED ? NULL : mem;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "Usage: %s <shm_name>\n", argv[0]);
        return 3;
    }
    struct peak_frame *frame = attach(argv[1]);
    if (!frame) {
        perror("inputmeter: shared memory");
        return 3;
    }
    jack_client_t *client = jack_client_open("pistomp-inputmeter", JackNoStartServer, NULL);
    if (!client) {
        fprintf(stderr, "inputmeter: cannot open a JACK client\n");
        return 1;
    }
    jack_on_shutdown(client, on_shutdown, NULL);
    jack_set_process_callback(client, process, frame);
    for (int k = 0; k < INPUTS; k++) {
        char name[8];
        snprintf(name, sizeof name, "in_%d", k + 1);
        ports[k] = jack_port_register(client, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
        if (!ports[k])
            return 1;
    }
    if (jack_activate(client))
        return 1;
    for (int k = 0; k < INPUTS; k++)
        if (jack_connect(client, capture_ports[k], jack_port_name(ports[k])))
            fprintf(stderr, "inputmeter: cannot connect %s\n", capture_ports[k]);

    char line[16];
    while (fgets(line, sizeof line, stdin) && strcmp(line, "stop\n") != 0)
        ;
    jack_client_close(client);
    return 0;
}
