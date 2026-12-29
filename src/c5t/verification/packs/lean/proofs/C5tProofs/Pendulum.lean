import Mathlib

/-!
# FX-DERIV: sin θ ≈ θ is an approximation, with a proven error bound

|sin θ - θ| ≤ |θ|^3 / 4 for |θ| ≤ 1, and within |θ| / 400 for |θ| ≤ 0.1 rad.
An approximation, never an equivalence. The period T = 2.006 s is a number for the
phys pack, not a theorem here.
-/

namespace C5t.Pendulum

theorem small_angle_error (θ : ℝ) (h : |θ| ≤ 1) : |Real.sin θ - θ| ≤ |θ| ^ 3 / 4 := by
  have hb := Real.sin_bound h
  have h3 : |θ ^ 3 / 6| = |θ| ^ 3 / 6 := by
    rw [abs_div, abs_pow]
    norm_num
  have htri := abs_sub_le (Real.sin θ) (θ - θ ^ 3 / 6) θ
  have e : θ - θ ^ 3 / 6 - θ = -(θ ^ 3 / 6) := by ring
  rw [e, abs_neg, h3] at htri
  have h5 : |θ| ^ 5 ≤ |θ| ^ 3 :=
    pow_le_pow_of_le_one (abs_nonneg θ) h (by decide)
  nlinarith [pow_nonneg (abs_nonneg θ) 3]

theorem small_angle_within_tenth (θ : ℝ) (h : |θ| ≤ 1 / 10) :
    |Real.sin θ - θ| ≤ |θ| / 400 := by
  have hθ := abs_nonneg θ
  have he := small_angle_error θ (by linarith)
  have hsq := mul_le_mul_of_nonneg_left (mul_le_mul h h hθ (by norm_num)) hθ
  nlinarith

end C5t.Pendulum
