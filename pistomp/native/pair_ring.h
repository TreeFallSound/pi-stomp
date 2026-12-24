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

#ifndef PAIR_RING_H
#define PAIR_RING_H

#include <math.h>
#include <stdatomic.h>
#include <stdint.h>

#define PAIR_SLOTS 1024

/* PairFrame in pair_ring.py; tests/test_native_layout.py compares the two. */
struct pair_frame {
    _Atomic uint32_t write_index;
    float pairs[PAIR_SLOTS][2];
};

static inline void pair_ring_push(struct pair_frame *ring, float first, float second)
{
    uint32_t index = atomic_load_explicit(&ring->write_index, memory_order_relaxed);
    ring->pairs[index % PAIR_SLOTS][0] = first;
    ring->pairs[index % PAIR_SLOTS][1] = second;
    atomic_store_explicit(&ring->write_index, index + 1, memory_order_release);
}

static inline float peak(const float *samples, uint32_t count)
{
    float highest = 0.0f;
    for (uint32_t i = 0; i < count; i++) {
        float level = fabsf(samples[i]);
        if (level > highest)
            highest = level;
    }
    return highest;
}

static inline float rms(const float *samples, uint32_t count)
{
    double sum = 0.0;
    for (uint32_t i = 0; i < count; i++)
        sum += (double)samples[i] * samples[i];
    return count ? (float)sqrt(sum / count) : 0.0f;
}

#endif
