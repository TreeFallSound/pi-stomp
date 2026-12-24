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

#ifndef PITCH_H
#define PITCH_H

#include <stdint.h>

#define PITCH_WINDOW 6144 /* longer reads low strings better, and follows note changes more slowly */
#define PITCH_FRAME 7746  /* the window, plus the longest period: 30 Hz at 48 kHz */
#define PITCH_RATE_HZ 20

#define PITCH_FFT 8192
#define PITCH_MAX_LAG (PITCH_FRAME - PITCH_WINDOW)
#define PITCH_MEDIAN 5 /* at 20 Hz this outlives YIN's octave errors on an attack */

struct pitch {
    double sample_rate;
    int min_lag, max_lag;

    float previous_rms;
    int holdoff;
    float history[PITCH_MEDIAN];
    int history_length;

    float hz;           /* what to show, or 0 for nothing */
    uint32_t estimates; /* how many times YIN has found a pitch */

    float cos_table[PITCH_FFT], sin_table[PITCH_FFT];
    uint16_t reversed[PITCH_FFT];
    float re[PITCH_FFT], im[PITCH_FFT];
    float difference[PITCH_MAX_LAG + 1];
};

void pitch_init(struct pitch *pitch, double sample_rate);

/* The pitch of PITCH_FRAME samples, or 0 if YIN is not sure. */
float pitch_detect(struct pitch *pitch, const float *frame);

/* Call at PITCH_RATE_HZ with the latest samples. Updates hz and estimates. */
void pitch_update(struct pitch *pitch, const float *frame);

#endif
