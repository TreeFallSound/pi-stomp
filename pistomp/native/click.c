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

#include "click.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define DECAY_S 0.060 /* five time constants */

static float *burst(double sample_rate, int length, double hz, double volume)
{
    float *wave = malloc(length * sizeof *wave);
    for (int i = 0; wave && i < length; i++) {
        double t = i / sample_rate;
        wave[i] = (float)(volume * sin(2.0 * M_PI * hz * t) * exp(-t / (DECAY_S / 5.0)));
    }
    return wave;
}

int click_init(struct click *click, double sample_rate)
{
    memset(click, 0, sizeof *click);
    click->sample_rate = sample_rate;
    click->length = (int)(DECAY_S * sample_rate);
    click->accent = burst(sample_rate, click->length, 1000.0, 0.80);
    click->normal = burst(sample_rate, click->length, 700.0, 0.55);
    return click->accent && click->normal ? 0 : -1;
}

void click_reset(struct click *click)
{
    click->wave = NULL;
    click->locked = 0;
}

static void play(struct click *click, float *out, int frames)
{
    int count = click->length - click->wave_pos;
    if (count > frames)
        count = frames;
    for (int i = 0; i < count; i++)
        out[i] += click->wave_gain * click->wave[click->wave_pos + i];
    click->wave_pos += count;
    if (click->wave_pos >= click->length)
        click->wave = NULL;
}

void click_render(struct click *click, const struct transport *at, float gain, float *out, int frames)
{
    memset(out, 0, frames * sizeof *out);
    if (!at->rolling) {
        click_reset(click);
        return;
    }
    if (at->beats_per_minute <= 0.0)
        return;

    int beats_per_bar = at->beats_per_bar >= 1.0 ? (int)at->beats_per_bar : 1;
    double ticks_per_beat = at->ticks_per_beat > 0.0 ? at->ticks_per_beat : 1920.0;
    double samples_per_beat = click->sample_rate * 60.0 / at->beats_per_minute;

    if (click->wave)
        play(click, out, frames);

    /* The tick is an integer, 12.5 samples at 120 bpm, and rounding it down only ever
     * makes this estimate late. So the smallest estimate is the best one. */
    double elapsed = (at->bar - 1.0) * beats_per_bar + (at->beat - 1.0) + at->tick / ticks_per_beat;
    double estimate = at->frame - elapsed * samples_per_beat;

    /* More than a tick late means the transport master moved the grid: a seek, or a tap. */
    if (!click->locked || at->beats_per_minute != click->beats_per_minute ||
        beats_per_bar != click->beats_per_bar ||
        estimate > click->origin + samples_per_beat / ticks_per_beat + 1.0) {
        click->locked = 1;
        click->origin = estimate;
        click->beats_per_minute = at->beats_per_minute;
        click->beats_per_bar = beats_per_bar;
        click->beat = (int64_t)ceil((at->frame - estimate) / samples_per_beat) - 1;
    } else if (estimate < click->origin) {
        click->origin = estimate;
    }

    for (;;) {
        int64_t beat = click->beat + 1;
        double onset = rint(click->origin + beat * samples_per_beat) - at->frame;
        if (onset >= frames)
            break;
        int start = onset > 0.0 ? (int)onset : 0; /* the origin can move back past a beat */
        click->wave = beat % beats_per_bar == 0 ? click->accent : click->normal;
        click->wave_gain = gain;
        click->wave_pos = 0;
        click->beat = beat;
        play(click, out + start, frames - start);
    }
}
