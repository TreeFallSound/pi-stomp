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

#ifndef INPUT_PEAK_H
#define INPUT_PEAK_H

#include <math.h>

#define OFFSET_SETTLE_S 1.0f

/* Codecs add a constant offset to an input, up to -51 dBFS on the IQaudIO. It
 * would hide anything quieter, so measure the peak from a slow average. */
static inline float input_peak(const float *samples, unsigned frames, float sample_rate, float *offset)
{
    float low = samples[0], high = samples[0], sum = 0.0f;
    for (unsigned i = 0; i < frames; i++) {
        low = fminf(low, samples[i]);
        high = fmaxf(high, samples[i]);
        sum += samples[i];
    }
    float weight = fminf(1.0f, frames / (OFFSET_SETTLE_S * sample_rate));
    *offset += weight * (sum / frames - *offset);
    return fmaxf(high - *offset, *offset - low);
}

#endif
