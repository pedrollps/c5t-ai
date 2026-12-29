/*
 * First-order RC low-pass filter in fixed point (c5t firmware pack, FX-RC).
 *
 * Input and output are Q15 (int16_t, value = code / 2^15). The state is kept in
 * Q31 (int32_t, value = code / 2^31) so the rounding of each update stays far
 * below one output LSB. A Q15 state would round by up to 0.5 LSB per step and
 * that error builds up to 0.5 / k LSB (about 50 LSB for FX-RC): a dead band.
 *
 * Update (difference form, DC gain exactly 1):
 *     s[n] = s[n-1] + round(k * (x[n] - s[n-1]))     k = 1 - e^(-dt/tau), Q15
 *     y[n] = sat16(round(s[n] / 2^16))
 *
 * Rounding is half up (add half an LSB, then shift right).
 */
#ifndef RC_LPF_Q15_H
#define RC_LPF_Q15_H

#include <stdint.h>

typedef struct {
    int32_t s;   /* state, Q31 */
    int16_t k;   /* coefficient 1 - a, Q15, 1..32767 */
} rc_lpf_q15_t;

/* Start the filter at output y0 (Q15) with coefficient k_q15 (Q15). */
void rc_lpf_q15_init(rc_lpf_q15_t *f, int16_t k_q15, int16_t y0);

/* Feed one input sample (Q15) and return the new output sample (Q15). */
int16_t rc_lpf_q15_step(rc_lpf_q15_t *f, int16_t x);

#endif /* RC_LPF_Q15_H */
