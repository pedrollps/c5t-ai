import Mathlib

/-!
# FX-RC: the discrete first-order low-pass

y[n+1] = a * y[n] + (1 - a) * x[n], with a = exp(-dt/tau).
Real-number model only: it says nothing about floating point or the Q15 C code
(the firmware pack checks that part).
-/

namespace C5t.RcFilter

/-- One step of the filter. -/
def step (a y x : ℝ) : ℝ := a * y + (1 - a) * x

/-- Output after n samples of the input u, starting from y0. -/
def output (a y0 : ℝ) (u : ℕ → ℝ) : ℕ → ℝ
  | 0 => y0
  | n + 1 => step a (output a y0 u n) (u n)

theorem coefficient_in_unit_interval (tau dt : ℝ) (htau : 0 < tau) (hdt : 0 < dt) :
    0 < Real.exp (-dt / tau) ∧ Real.exp (-dt / tau) < 1 := by
  refine ⟨Real.exp_pos _, ?_⟩
  rw [← Real.exp_zero, Real.exp_lt_exp]
  exact div_neg_of_neg_of_pos (by linarith) htau

theorem output_bounded (a M y0 : ℝ) (u : ℕ → ℝ) (ha0 : 0 ≤ a) (ha1 : a ≤ 1)
    (hy0 : |y0| ≤ M) (hu : ∀ n, |u n| ≤ M) : ∀ n, |output a y0 u n| ≤ M := by
  intro n
  induction n with
  | zero => simpa [output] using hy0
  | succ k ih =>
    have h1 : 0 ≤ 1 - a := by linarith
    obtain ⟨hl, hr⟩ := abs_le.mp ih
    obtain ⟨ul, ur⟩ := abs_le.mp (hu k)
    simp only [output, step]
    rw [abs_le]
    constructor
    · nlinarith [mul_nonneg ha0 (by linarith : (0 : ℝ) ≤ output a y0 u k + M),
        mul_nonneg h1 (by linarith : (0 : ℝ) ≤ u k + M)]
    · nlinarith [mul_nonneg ha0 (by linarith : (0 : ℝ) ≤ M - output a y0 u k),
        mul_nonneg h1 (by linarith : (0 : ℝ) ≤ M - u k)]

theorem filter_bounded (tau dt M y0 : ℝ) (u : ℕ → ℝ) (htau : 0 < tau) (hdt : 0 < dt)
    (hy0 : |y0| ≤ M) (hu : ∀ n, |u n| ≤ M) :
    ∀ n, |output (Real.exp (-dt / tau)) y0 u n| ≤ M := by
  obtain ⟨h0, h1⟩ := coefficient_in_unit_interval tau dt htau hdt
  exact output_bounded _ M y0 u h0.le h1.le hy0 hu

end C5t.RcFilter
