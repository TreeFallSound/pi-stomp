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

#ifndef TUNER_FRAME_H
#define TUNER_FRAME_H

#include <stdatomic.h>
#include <stdint.h>

/* TunerFrame in pistomp/tuner/client.py; tests/test_native_layout.py compares the two.
 * seq is odd while the rest is being written. */
struct tuner_frame {
    _Atomic uint32_t seq;
    _Atomic float hz; /* 0 for no pitch */
    _Atomic double ts;
};

#endif
