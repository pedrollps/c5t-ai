import Mathlib

noncomputable section

/-!
# FX-MSD: energy of the mass-spring-damper

m x'' + c x' + k x = 0. The energy E = m v^2 / 2 + k x^2 / 2 changes at the rate
-c v^2, so it is constant when c = 0. Says nothing about RK4 or Euler.
-/

namespace C5t.MsdEnergy

/-- Mechanical energy at time t, for position x and velocity v. -/
def energy (m k : ℝ) (x v : ℝ → ℝ) (t : ℝ) : ℝ :=
  m * (v t * v t) / 2 + k * (x t * x t) / 2

theorem energy_rate (m c k : ℝ) (x v a : ℝ → ℝ) (t : ℝ)
    (hx : HasDerivAt x (v t) t) (hv : HasDerivAt v (a t) t)
    (heq : m * a t + c * v t + k * x t = 0) :
    HasDerivAt (energy m k x v) (-(c * (v t * v t))) t := by
  show HasDerivAt (fun s => m * (v s * v s) / 2 + k * (x s * x s) / 2) _ t
  have h1 := ((hv.mul hv).const_mul m).div_const 2
  have h2 := ((hx.mul hx).const_mul k).div_const 2
  convert h1.add h2 using 1 <;> first | rfl | linear_combination (-(v t)) * heq

theorem energy_conserved (m k : ℝ) (x v a : ℝ → ℝ)
    (hx : ∀ t, HasDerivAt x (v t) t) (hv : ∀ t, HasDerivAt v (a t) t)
    (heq : ∀ t, m * a t + k * x t = 0) (s t : ℝ) :
    energy m k x v s = energy m k x v t := by
  have hd : ∀ u, HasDerivAt (energy m k x v) 0 u := by
    intro u
    have h := energy_rate m 0 k x v a u (hx u) (hv u) (by simpa using heq u)
    simpa using h
  exact is_const_of_deriv_eq_zero (fun u => (hd u).differentiableAt) (fun u => (hd u).deriv) s t

end C5t.MsdEnergy
