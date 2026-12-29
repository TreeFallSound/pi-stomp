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

#ifndef CLICK_H
#define CLICK_H

#include <stdint.h>

/* What the click needs from jack_position_t. */
struct transport {
    int32_t rolling; /* and the BBT fields are valid */
    uint32_t frame;
    int32_t bar, beat;
    double tick, ticks_per_beat, beats_per_bar, beats_per_minute;
};

struct click {
    double sample_rate;
    float *accent, *normal;
    int length;

    const float *wave; /* sounding now, or NULL */
    float wave_gain;
    int wave_pos;

    int locked;
    double origin; /* the frame of beat 0 of this tempo segment */
    double beats_per_minute;
    int beats_per_bar;
    int64_t beat; /* the last beat that clicked */
};

/* 0 on success. */
int click_init(struct click *click, double sample_rate);
void click_reset(struct click *click);
void click_render(struct click *click, const struct transport *at, float gain, float *out, int frames);

#endif
