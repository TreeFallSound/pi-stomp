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

#include "client.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

_Noreturn void usage(const char *text)
{
    fprintf(stderr, "Usage: %s\n", text);
    exit(3);
}

void *attach_frame(const char *name, size_t size)
{
    char path[256];
    snprintf(path, sizeof path, "/%s", name);
    int fd = shm_open(path, O_RDWR, 0);
    void *frame = fd < 0 ? MAP_FAILED : mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (frame == MAP_FAILED) {
        fprintf(stderr, "shared memory %s: %s\n", path, strerror(errno));
        exit(3);
    }
    close(fd);
    return frame;
}

static void on_shutdown(void *arg)
{
    (void)arg;
    _exit(1); /* main is blocked on stdin */
}

jack_client_t *open_client(const char *name, JackProcessCallback process, void *arg)
{
    jack_client_t *client = jack_client_open(name, JackNoStartServer, NULL);
    if (!client) {
        fprintf(stderr, "%s: cannot open a JACK client\n", name);
        exit(1);
    }
    jack_on_shutdown(client, on_shutdown, NULL);
    jack_set_process_callback(client, process, arg);
    return client;
}

jack_port_t *add_port(jack_client_t *client, const char *name, unsigned long flags)
{
    jack_port_t *port = jack_port_register(client, name, JACK_DEFAULT_AUDIO_TYPE, flags, 0);
    if (!port) {
        fprintf(stderr, "%s: cannot register port %s\n", jack_get_client_name(client), name);
        exit(1);
    }
    return port;
}

void activate(jack_client_t *client)
{
    if (jack_activate(client)) {
        fprintf(stderr, "%s: cannot activate\n", jack_get_client_name(client));
        exit(1);
    }
}

bool connect_ports(jack_client_t *client, const char *from, const char *to)
{
    int error = jack_connect(client, from, to);
    if (!error || error == EEXIST)
        return true;
    fprintf(stderr, "%s: cannot connect %s to %s\n", jack_get_client_name(client), from, to);
    return false;
}

void wait_for_stop(void)
{
    char line[16];
    while (fgets(line, sizeof line, stdin) && strcmp(line, "stop\n") != 0)
        ;
}
