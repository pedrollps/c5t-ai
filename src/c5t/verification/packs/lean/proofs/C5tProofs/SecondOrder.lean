import Mathlib

/-!
# FX-2ND: the standard second-order system is stable

Every root of s^2 + 2 zeta omega s + omega^2 has a negative real part when
zeta > 0 and omega > 0. Says nothing about the PI zero or the overshoot numbers.
-/

namespace C5t.SecondOrder

theorem roots_left_half_plane (ζ ω : ℝ) (hζ : 0 < ζ) (hω : 0 < ω) (z : ℂ)
    (hz : z ^ 2 + ((2 * ζ * ω : ℝ) : ℂ) * z + ((ω ^ 2 : ℝ) : ℂ) = 0) : z.re < 0 := by
  have hre : z.re * z.re - z.im * z.im + 2 * ζ * ω * z.re + ω ^ 2 = 0 := by
    have h := congrArg Complex.re hz
    simp only [pow_two, Complex.add_re, Complex.mul_re, Complex.ofReal_re,
      Complex.ofReal_im, Complex.zero_re] at h
    linear_combination h
  have him : z.im * (z.re + ζ * ω) = 0 := by
    have h := congrArg Complex.im hz
    simp only [pow_two, Complex.add_im, Complex.mul_im, Complex.ofReal_re,
      Complex.ofReal_im, Complex.zero_im] at h
    linear_combination (1 / 2 : ℝ) * h
  by_contra hx
  push_neg at hx
  have hζω : 0 < ζ * ω := mul_pos hζ hω
  have him0 : z.im = 0 := by
    rcases mul_eq_zero.mp him with h | h
    · exact h
    · linarith
  rw [him0] at hre
  nlinarith [mul_nonneg hζω.le hx, mul_self_nonneg z.re, pow_pos hω 2]

end C5t.SecondOrder
