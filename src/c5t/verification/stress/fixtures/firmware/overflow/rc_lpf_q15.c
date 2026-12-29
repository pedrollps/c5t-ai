/* First-order RC low-pass filter in fixed point. See rc_lpf_q15.h. */
#include "rc_lpf_q15.h"

#define Q15_ONE_IN_Q31 65536      /* 2^16: moves a Q15 code to Q31 */
#define HALF_Q15_PRODUCT 16384    /* 2^14: half an LSB before the >> 15 */
#define HALF_Q31_TO_Q15 32768     /* 2^15: half an LSB before the >> 16 */
#define Q15_SCALE 32768           /* 2^15 */

/*
 * No shifts of signed values (MISRA C:2012 rule 10.1): scaling down is a floor
 * division, which gives the same result as an arithmetic right shift on every
 * compiler, and scaling up is a multiplication.
 */

static int64_t floor_div(int64_t n, int64_t d)
{
    int64_t q = n / d;
    if (((n % d) != 0) && (n < 0)) {
        q = q - 1;
    }
    return q;
}

static int16_t sat16(int64_t v)
{
    int16_t out;
    if (v > INT16_MAX) {
        out = INT16_MAX;
    } else if (v < INT16_MIN) {
        out = INT16_MIN;
    } else {
        out = (int16_t)v;
    }
    return out;
}

void rc_lpf_q15_init(rc_lpf_q15_t *f, int16_t k_q15, int16_t y0)
{
    f->k = k_q15;
    f->s = (int32_t)y0 * Q15_ONE_IN_Q31;
}

int16_t rc_lpf_q15_step(rc_lpf_q15_t *f, int16_t x)
{
    /* x - s needs 33 bits: |x - s| < 2^32. k * (x - s) needs 48 bits. */
    int32_t d32 = (int32_t)x * Q15_ONE_IN_Q31 - f->s;
    int64_t d = d32;
    int64_t p = (int64_t)f->k * d;
    int64_t step = floor_div(p + HALF_Q15_PRODUCT, Q15_SCALE);
    /* |step| <= |d| because k < 1, so s stays between s and x: no overflow. */
    f->s = (int32_t)((int64_t)f->s + step);
    return sat16(floor_div((int64_t)f->s + HALF_Q31_TO_Q15, Q15_ONE_IN_Q31));
}
