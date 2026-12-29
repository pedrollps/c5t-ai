within ;
model dcm_kt_ke "MUTANT of dcm: k_t = 0.12 while k_e = 0.100268, so converted power is not conserved"
  parameter Modelica.Units.SI.Resistance R = 1;
  parameter Modelica.Units.SI.Inductance L = 0.5;
  parameter Real k_e(unit = "V.s/rad") = 0.10026761414789406;
  parameter Real k_t(unit = "N.m/A") = 0.12;
  parameter Modelica.Units.SI.Inertia J = 0.01;
  parameter Real b(unit = "N.m.s/rad") = 0.1;
  parameter Modelica.Units.SI.Voltage V = 12;
  parameter Modelica.Units.SI.Torque tau_load = 0;
  output Modelica.Units.SI.Current i(start = 0, fixed = true);
  output Modelica.Units.SI.AngularVelocity w(start = 0, fixed = true);
  output Modelica.Units.SI.Power p_in = V * i;
  output Modelica.Units.SI.Power p_r = R * i ^ 2;
  output Modelica.Units.SI.Power p_b = b * w ^ 2;
  output Modelica.Units.SI.Power p_load = tau_load * w;
  output Modelica.Units.SI.Energy e_store = L * i ^ 2 / 2 + J * w ^ 2 / 2;
equation
  L * der(i) = V - R * i - k_e * w;
  J * der(w) = k_t * i - b * w - tau_load;
end dcm_kt_ke;
