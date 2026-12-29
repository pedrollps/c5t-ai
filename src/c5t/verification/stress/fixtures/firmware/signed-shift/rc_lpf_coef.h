/*
 * Coefficient for FX-RC: R = 10 kOhm, C = 100 uF, tau = 1 s, dt = 10 ms.
 *     a = e^(-dt/tau) = 0.990049834
 *     k = 1 - a       = 0.009950166
 *     K = round(k * 2^15) = round(326.047) = 326
 * The firmware check derives K again from tau and dt and fails if this differs.
 */
#ifndef RC_LPF_COEF_H
#define RC_LPF_COEF_H

#define RC_LPF_K_Q15 326

#endif /* RC_LPF_COEF_H */
