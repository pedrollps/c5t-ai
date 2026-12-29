within ;
model msd "Mass-spring-damper released from rest at x0, no external force"
  parameter Modelica.Units.SI.Mass m = 1 "Mass";
  parameter Modelica.Units.SI.TranslationalSpringConstant k = 100 "Spring stiffness";
  parameter Modelica.Units.SI.TranslationalDampingConstant d = 2 "Damping";
  parameter Modelica.Units.SI.Position x0 = 1 "Initial position";
  Modelica.Mechanics.Translational.Components.Fixed fixed(s0 = 0);
  Modelica.Mechanics.Translational.Components.SpringDamper springDamper(c = k, d = d, s_rel0 = 0);
  Modelica.Mechanics.Translational.Components.Mass mass(m = m, L = 0, s(start = x0, fixed = true), v(start = 0, fixed = true));
  output Modelica.Units.SI.Position x = mass.s "Position";
  output Modelica.Units.SI.Velocity v = mass.v "Velocity";
equation
  connect(fixed.flange, springDamper.flange_a);
  connect(springDamper.flange_b, mass.flange_a);
end msd;
