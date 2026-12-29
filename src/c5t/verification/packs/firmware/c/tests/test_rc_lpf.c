/* Unity unit tests for the Q15 RC low-pass filter (FX-RC: tau = 1 s, dt = 10 ms). */
#include "unity.h"
#include "rc_lpf_coef.h"
#include "rc_lpf_q15.h"

#define STEPS_PER_TAU 100
#define HALF_SCALE 16384

static rc_lpf_q15_t filt;

void setUp(void) { rc_lpf_q15_init(&filt, RC_LPF_K_Q15, 0); }

void tearDown(void) {}

static int16_t run(int16_t x, int n)
{
    int16_t y = 0;
    for (int i = 0; i < n; i++) {
        y = rc_lpf_q15_step(&filt, x);
    }
    return y;
}

static void test_coefficient_is_the_fx_rc_design(void)
{
    /* round((1 - exp(-dt / tau)) * 2^15) with dt / tau = 0.01 */
    TEST_ASSERT_EQUAL_INT(326, RC_LPF_K_Q15);
}

static void test_first_step_from_rest(void)
{
    /* s = round(326 * 16384 * 2^16 / 2^15) in Q31, output = round(s / 2^16) = 163 */
    TEST_ASSERT_EQUAL_INT16(163, rc_lpf_q15_step(&filt, HALF_SCALE));
}

static void test_one_time_constant_reaches_63_percent(void)
{
    /* 16384 * (1 - (1 - 326 / 32768)^100) = 10355.8 */
    TEST_ASSERT_INT16_WITHIN(1, 10356, run(HALF_SCALE, STEPS_PER_TAU));
}

static void test_dc_gain_is_exactly_one(void)
{
    TEST_ASSERT_EQUAL_INT16(HALF_SCALE, run(HALF_SCALE, 40 * STEPS_PER_TAU));
    TEST_ASSERT_EQUAL_INT16(-1234, run(-1234, 40 * STEPS_PER_TAU));
}

static void test_negative_step_mirrors_positive(void)
{
    int16_t up = run(HALF_SCALE, STEPS_PER_TAU);
    rc_lpf_q15_init(&filt, RC_LPF_K_Q15, 0);
    int16_t down = run(-HALF_SCALE, STEPS_PER_TAU);
    TEST_ASSERT_INT16_WITHIN(1, -up, down);
}

static void test_holds_at_the_rails(void)
{
    rc_lpf_q15_init(&filt, RC_LPF_K_Q15, INT16_MAX);
    TEST_ASSERT_EQUAL_INT16(INT16_MAX, run(INT16_MAX, 500));
    rc_lpf_q15_init(&filt, RC_LPF_K_Q15, INT16_MIN);
    TEST_ASSERT_EQUAL_INT16(INT16_MIN, run(INT16_MIN, 500));
}

static void test_full_swing_never_overshoots(void)
{
    rc_lpf_q15_init(&filt, RC_LPF_K_Q15, INT16_MIN);
    int16_t last = INT16_MIN;
    for (int i = 0; i < 20 * STEPS_PER_TAU; i++) {
        int16_t y = rc_lpf_q15_step(&filt, INT16_MAX);
        TEST_ASSERT_TRUE(y >= last);
        last = y;
    }
    TEST_ASSERT_EQUAL_INT16(INT16_MAX, last);
}

static void test_start_value_is_kept(void)
{
    rc_lpf_q15_init(&filt, RC_LPF_K_Q15, 5000);
    TEST_ASSERT_EQUAL_INT16(5000, rc_lpf_q15_step(&filt, 5000));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_coefficient_is_the_fx_rc_design);
    RUN_TEST(test_first_step_from_rest);
    RUN_TEST(test_one_time_constant_reaches_63_percent);
    RUN_TEST(test_dc_gain_is_exactly_one);
    RUN_TEST(test_negative_step_mirrors_positive);
    RUN_TEST(test_holds_at_the_rails);
    RUN_TEST(test_full_swing_never_overshoots);
    RUN_TEST(test_start_value_is_kept);
    return UNITY_END();
}
