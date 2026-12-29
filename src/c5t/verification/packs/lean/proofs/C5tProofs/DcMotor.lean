import Mathlib

noncomputable section

/-!
# FX-DCM: DC motor steady state and torque-speed line

Steady state of V = R i + k_e w and k_t i = b w (no load torque), and the line
T(w) = k_t (V - k_e w) / R. SI units are assumed in the statement, not checked
(the units layer checks k_e in V*s/rad).
-/

namespace C5t.DcMotor

theorem steady_state (V R b kt ke : ℝ) (hR : 0 < R) (hb : 0 ≤ b) (hkt : 0 < kt)
    (hke : 0 < ke) :
    V = R * (b * V / (R * b + kt * ke)) + ke * (kt * V / (R * b + kt * ke)) ∧
    kt * (b * V / (R * b + kt * ke)) = b * (kt * V / (R * b + kt * ke)) := by
  have hD : R * b + kt * ke ≠ 0 :=
    ne_of_gt (by linarith [mul_pos hkt hke, mul_nonneg hR.le hb])
  constructor
  · have e : R * (b * V / (R * b + kt * ke)) + ke * (kt * V / (R * b + kt * ke)) =
        V * (R * b + kt * ke) / (R * b + kt * ke) := by ring
    rw [e, mul_div_assoc, div_self hD, mul_one]
  · ring

/-- Torque at speed w with the armature at voltage V (no inductance, steady state). -/
def torque (V R kt ke w : ℝ) : ℝ := kt * (V - ke * w) / R

theorem torque_speed_line (V R kt ke : ℝ) (hke : ke ≠ 0) :
    torque V R kt ke 0 = kt * V / R ∧ torque V R kt ke (V / ke) = 0 ∧
    ∀ w, torque V R kt ke w = kt * V / R - kt * ke / R * w := by
  have hc : ke * (V / ke) = V := by field_simp
  refine ⟨by simp only [torque, mul_zero, sub_zero], ?_, fun w => ?_⟩
  · simp only [torque]
    rw [hc, sub_self, mul_zero, zero_div]
  · simp only [torque]
    ring

end C5t.DcMotor
