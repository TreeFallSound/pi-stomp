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

/* YIN: de Cheveigne & Kawahara (2002), J. Acoust. Soc. Am. 111(4). */

#include "pitch.h"

#include <math.h>
#include <string.h>

#define MIN_HZ 30.0
#define MAX_HZ 1300.0
#define THRESHOLD 0.10f
#define TROUGH_BAND 0.05f

#define SILENCE_RMS 0.002f /* about -54 dBFS */
#define ONSET_RATIO 4.0f   /* a jump this big is a new note */
#define ONSET_HOLDOFF 1    /* frames to skip while its attack passes */

void pitch_init(struct pitch *p, double sample_rate)
{
    memset(p, 0, sizeof *p);
    p->sample_rate = sample_rate;
    p->min_lag = (int)fmax(2.0, sample_rate / MAX_HZ);
    p->max_lag = (int)fmin(PITCH_MAX_LAG, (int)(sample_rate / MIN_HZ) + 1);

    /* Each stage's twiddles are contiguous, from [half], so the butterflies vectorise. */
    for (int half = 1; half < PITCH_FFT; half *= 2)
        for (int k = 0; k < half; k++) {
            p->cos_table[half + k] = (float)cos(M_PI * k / half);
            p->sin_table[half + k] = (float)-sin(M_PI * k / half);
        }
    for (int i = 1; i < PITCH_FFT; i++)
        p->reversed[i] = (uint16_t)(p->reversed[i / 2] / 2 | (i % 2 ? PITCH_FFT / 2 : 0));
}

static void fft(const struct pitch *p, float *restrict re, float *restrict im)
{
    for (int i = 0; i < PITCH_FFT; i++) {
        int j = p->reversed[i];
        if (i < j) {
            float r = re[i], m = im[i];
            re[i] = re[j], im[i] = im[j];
            re[j] = r, im[j] = m;
        }
    }
    for (int half = 1; half < PITCH_FFT; half *= 2) {
        const float *restrict c = p->cos_table + half, *restrict s = p->sin_table + half;
        for (int start = 0; start < PITCH_FFT; start += 2 * half) {
            float *restrict ar = re + start, *restrict ai = im + start;
            float *restrict br = ar + half, *restrict bi = ai + half;
            for (int k = 0; k < half; k++) {
                float r = br[k] * c[k] - bi[k] * s[k];
                float m = br[k] * s[k] + bi[k] * c[k];
                br[k] = ar[k] - r, bi[k] = ai[k] - m;
                ar[k] += r, ai[k] += m;
            }
        }
    }
}

/* Leaves the window's correlation with the frame, at each lag up to PITCH_MAX_LAG, in re. */
static void correlate(struct pitch *p, const float *frame)
{
    float *re = p->re, *im = p->im;

    /* Both inputs are real, so one transform does for the two. Lags up to PITCH_MAX_LAG
     * stay inside the frame, so nothing wraps although the FFT is barely longer. */
    memcpy(re, frame, PITCH_FRAME * sizeof *re);
    memset(re + PITCH_FRAME, 0, (PITCH_FFT - PITCH_FRAME) * sizeof *re);
    memcpy(im, frame, PITCH_WINDOW * sizeof *im);
    memset(im + PITCH_WINDOW, 0, (PITCH_FFT - PITCH_WINDOW) * sizeof *im);
    fft(p, re, im);

    /* The conjugate of the cross spectrum: transforming that again inverts it. */
    for (int k = 0; k <= PITCH_FFT / 2; k++) {
        int n = (PITCH_FFT - k) % PITCH_FFT;
        float sum_re = re[k] + re[n], sum_im = im[k] - im[n];
        float dif_re = re[k] - re[n], dif_im = im[k] + im[n];
        float r = (sum_re * dif_im - sum_im * dif_re) / (4.0f * PITCH_FFT);
        float m = (sum_re * dif_re + sum_im * dif_im) / (4.0f * PITCH_FFT);
        re[k] = r, im[k] = -m;
        re[n] = r, im[n] = m;
    }
    fft(p, re, im);
}

float pitch_detect(struct pitch *p, const float *frame)
{
    const int min_lag = p->min_lag, max_lag = p->max_lag;
    float *d = p->difference;

    correlate(p, frame);

    double energy = 0.0;
    for (int i = 0; i < PITCH_WINDOW; i++)
        energy += (double)frame[i] * frame[i];

    /* The difference function, divided by its mean over the shorter lags. */
    double lagged = energy, total = 0.0;
    d[0] = 1.0f;
    for (int lag = 1; lag <= max_lag; lag++) {
        double out = frame[lag - 1], in = frame[lag - 1 + PITCH_WINDOW];
        lagged += in * in - out * out;
        double difference = energy + lagged - 2.0 * p->re[lag];
        total += difference;
        d[lag] = total > 0.0 ? (float)(difference * lag / total) : 1.0f;
    }

    int lag = min_lag;
    while (lag < max_lag && !(d[lag] < THRESHOLD))
        lag++;
    if (lag >= max_lag)
        return 0.0f;
    while (lag + 1 <= max_lag && d[lag + 1] <= d[lag])
        lag++;

    /* The period is the centroid of the trough. A parabola through three points snaps to
     * one side of a flat trough, which wavered by 12 cents on the high strings. */
    float band = d[lag] + TROUGH_BAND;
    int low = lag, high = lag;
    while (low - 1 >= min_lag && d[low - 1] <= band)
        low--;
    while (high + 1 <= max_lag && d[high + 1] <= band)
        high++;

    double period = lag;
    if (high > low) {
        double moment = 0.0, weight = 0.0;
        for (int i = low; i <= high; i++) {
            moment += (double)i * (band - d[i]);
            weight += band - d[i];
        }
        period = moment / weight;
    } else if (min_lag < lag && lag < max_lag) {
        double curve = 2.0 * (2.0 * d[lag] - d[lag - 1] - d[lag + 1]);
        double shift = fabs(curve) > 1e-10 ? (d[lag - 1] - d[lag + 1]) / curve : 0.0;
        if (fabs(shift) < 1.0)
            period += shift;
    }
    return (float)(p->sample_rate / period);
}

static float median(const float *values, int count)
{
    float sorted[PITCH_MEDIAN];
    for (int i = 0; i < count; i++) {
        int j = i;
        for (; j > 0 && sorted[j - 1] > values[i]; j--)
            sorted[j] = sorted[j - 1];
        sorted[j] = values[i];
    }
    return (sorted[(count - 1) / 2] + sorted[count / 2]) / 2.0f;
}

void pitch_update(struct pitch *p, const float *frame)
{
    double sum = 0.0;
    for (int i = 0; i < PITCH_FRAME; i++)
        sum += (double)frame[i] * frame[i];
    float rms = (float)sqrt(sum / PITCH_FRAME), previous = p->previous_rms;
    p->previous_rms = rms;

    if (rms < SILENCE_RMS) {
        p->history_length = 0;
        p->holdoff = 0;
        p->hz = 0.0f;
        return;
    }
    if (rms > previous * ONSET_RATIO) {
        p->history_length = 0;
        p->holdoff = ONSET_HOLDOFF;
        p->hz = 0.0f;
    }
    if (p->holdoff > 0) {
        p->holdoff--;
        return;
    }

    float hz = pitch_detect(p, frame);
    if (hz <= 0.0f)
        return;
    if (p->history_length == PITCH_MEDIAN) {
        memmove(p->history, p->history + 1, (PITCH_MEDIAN - 1) * sizeof *p->history);
        p->history_length--;
    }
    p->history[p->history_length++] = hz;
    p->hz = median(p->history, p->history_length);
    p->estimates++;
}
