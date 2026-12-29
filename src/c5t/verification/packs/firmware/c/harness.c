/*
 * Host harness for the back-to-back check (not firmware).
 *
 *   harness --coef        print RC_LPF_K_Q15 and exit
 *   harness < input       input: y0, then one Q15 sample per token, until EOF
 *                         output: one Q15 output sample per line
 *
 * Exit codes: 0 ok, 3 a token is not an int16 value, 4 too many samples.
 */
#include <stdio.h>
#include <string.h>

#include "rc_lpf_coef.h"
#include "rc_lpf_q15.h"

#define MAX_SAMPLES 1000000L

static int read_q15(int16_t *out)
{
    long v = 0;
    int got = scanf("%ld", &v);
    if (got != 1) {
        return (got == EOF) ? 0 : -1;
    }
    if (v < INT16_MIN || v > INT16_MAX) {
        return -1;
    }
    *out = (int16_t)v;
    return 1;
}

int main(int argc, char **argv)
{
    rc_lpf_q15_t f;
    int16_t y0 = 0;
    int16_t x = 0;
    long count = 0;
    int got = 0;

    if (argc > 1 && strcmp(argv[1], "--coef") == 0) {
        printf("%d\n", RC_LPF_K_Q15);
        return 0;
    }
    if (read_q15(&y0) != 1) {
        return 3;
    }
    rc_lpf_q15_init(&f, (int16_t)RC_LPF_K_Q15, y0);
    while ((got = read_q15(&x)) == 1) {
        if (++count > MAX_SAMPLES) {
            return 4;
        }
        printf("%d\n", rc_lpf_q15_step(&f, x));
    }
    return (got == 0) ? 0 : 3;
}
