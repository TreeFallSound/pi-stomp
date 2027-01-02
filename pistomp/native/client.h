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

#ifndef CLIENT_H
#define CLIENT_H

#include <stdbool.h>
#include <stddef.h>

#include <jack/jack.h>

/* What every client shares. On failure these print a message and exit: 3 for bad
 * arguments or shared memory, 1 if JACK is absent or, later, goes away. */

_Noreturn void usage(const char *text);

/* Maps the segment that AudioProcessClient created. */
void *attach_frame(const char *name, size_t size);

jack_client_t *open_client(const char *name, JackProcessCallback process, void *arg);
jack_port_t *add_port(jack_client_t *client, const char *name, unsigned long flags);
void activate(jack_client_t *client);

/* Only warns, so one missing port does not cost the others. False if they are not connected. */
bool connect_ports(jack_client_t *client, const char *from, const char *to);

/* Blocks until "stop" or EOF on stdin. */
void wait_for_stop(void);

#endif
