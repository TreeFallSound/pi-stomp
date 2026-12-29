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

#ifndef PEAK_FRAME_H
#define PEAK_FRAME_H

#include <stdatomic.h>
#include <stdint.h>

#define INPUTS 2
#define SLOTS 1024

/* PeakFrame in ring.py; tests/test_inputmeter_layout.py compares the two. */
struct peak_frame {
    _Atomic uint32_t write_index;
    float peaks[SLOTS][INPUTS];
};

#endif
