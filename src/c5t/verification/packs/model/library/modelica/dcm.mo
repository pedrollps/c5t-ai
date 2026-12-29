within ;
model dcm "DC motor from rest (FX-DCM): armature circuit coupled to an inertia with viscous friction"
  parameter Modelica.Units.SI.Resistance R = 1 "Armature resistance";
  parameter Modelica.Units.SI.Inductance L = 0.5 "Armature inductance";
  parameter Real k_e(unit = "V.s/rad") = 0.10026761414789406 "Back-EMF constant (0.0105 V/rpm)";
  parameter Real k_t(unit = "N.m/A") = 0.10026761414789406 "Torque constant (equals k_e in SI)";
  parameter Modelica.Units.SI.Inertia J = 0.01 "Rotor and load inertia";
  parameter Real b(unit = "N.m.s/rad") = 0.1 "Viscous friction";
  parameter Modelica.Units.SI.Voltage V = 12 "Supply voltage step";
  parameter Modelica.Units.SI.Torque tau_load = 0 "Constant load torque";
  Modelica.Electrical.Analog.Sources.ConstantVoltage source(V = V);
  Modelica.Electrical.Analog.Basic.Resistor resistor(R = R);
  Modelica.Electrical.Analog.Basic.Inductor inductor(L = L, i(start = 0, fixed = true));
  Modelica.Electrical.Analog.Basic.RotationalEMF emf(k = k_e);
  Modelica.Electrical.Analog.Basic.Ground ground;
  Modelica.Mechanics.Rotational.Components.Inertia inertia(J = J, w(start = 0, fixed = true));
  Modelica.Mechanics.Rotational.Components.Damper damper(d = b);
  Modelica.Mechanics.Rotational.Components.Fixed fixed;
  Modelica.Mechanics.Rotational.Sources.ConstantTorque load(tau_constant = -tau_load);
  output Modelica.Units.SI.Current i = inductor.i "Armature current";
  output Modelica.Units.SI.AngularVelocity w = inertia.w "Speed";
  output Modelica.Units.SI.Power p_in = V * inductor.i "Electrical power in";
  output Modelica.Units.SI.Power p_r = R * inductor.i ^ 2 "Copper loss";
  output Modelica.Units.SI.Power p_b = b * inertia.w ^ 2 "Friction loss";
  output Modelica.Units.SI.Power p_load = tau_load * inertia.w "Power to the load";
  output Modelica.Units.SI.Energy e_store = L * inductor.i ^ 2 / 2 + J * inertia.w ^ 2 / 2
    "Energy stored in the inductance and the inertia";
equation
  assert(abs(k_t - k_e) <= 1e-12 * abs(k_e), "RotationalEMF has one constant: k_t must equal k_e");
  connect(source.p, resistor.p);
  connect(resistor.n, inductor.p);
  connect(inductor.n, emf.p);
  connect(emf.n, source.n);
  connect(source.n, ground.p);
  connect(emf.flange, inertia.flange_a);
  connect(inertia.flange_b, damper.flange_a);
  connect(damper.flange_b, fixed.flange);
  connect(inertia.flange_b, load.flange);
end dcm;
