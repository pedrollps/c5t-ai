// EMPS open-loop plant: rigid carriage (mass M) driven by force gtau*vir, asymmetric viscous + Coulomb friction.
model BenchModel
  "EMPS prismatic drive: force vir [N-equivalent drive command] -> carriage position qm [m]"
  parameter String inputFile = "/work/data/train/train_u.txt" "table file with the input record";
  parameter Real y0 = 0 "first measured position sample [m]";
  parameter Real dy0 = 0 "initial slope estimate [m/s]";
  parameter Real gtau = 35.15 "drive gain (dataset authors' value) [N per unit vir]";
  parameter Modelica.Units.SI.Mass M = @M@ "moving mass seen at the load side";
  parameter Modelica.Units.SI.TranslationalDampingConstant Fvp = 138.452685 "viscous friction, v>0 [N.s/m]";
  parameter Modelica.Units.SI.TranslationalDampingConstant Fvm = 224.401096 "viscous friction, v<0 [N.s/m]";
  parameter Modelica.Units.SI.Force Fcp = 23.231328 "Coulomb friction, v>0";
  parameter Modelica.Units.SI.Force Fcm = 22.807158 "Coulomb friction, v<0";
  parameter Modelica.Units.SI.Velocity vs = 1e-3 "Coulomb sign smoothing velocity (fixed, not fitted)";
  parameter Modelica.Units.SI.Velocity ve = 1e-3 "viscous branch smoothing velocity (fixed, not fitted)";
  Modelica.Blocks.Sources.CombiTimeTable uTab(tableOnFile = true, tableName = "u", fileName = inputFile,
    columns = {2}, smoothness = Modelica.Blocks.Types.Smoothness.LinearSegments,
    extrapolation = Modelica.Blocks.Types.Extrapolation.HoldLastPoint,
    timeEvents = Modelica.Blocks.Types.TimeEvents.NoTimeEvents);
  Modelica.Blocks.Interfaces.RealOutput y "simulated carriage position [m]";
  Modelica.Units.SI.Position q(start = y0, fixed = true) "carriage position";
  Modelica.Units.SI.Velocity v(start = dy0, fixed = true) "carriage velocity";
  Modelica.Units.SI.Force Fdrive "drive force gtau*vir";
  Modelica.Units.SI.Force Fvisc "viscous friction force";
  Modelica.Units.SI.Force Fcoul "Coulomb friction force";
  Modelica.Units.SI.Force Ffric "total friction force";
  Real vpos(unit = "m/s") "smooth max(v,0)";
  Real wpos "smooth weight of the positive-direction branch (0..1)";
equation
  Fdrive = gtau * uTab.y[1];
  vpos = 0.5 * (v + sqrt(v * v + ve * ve)) - 0.5 * ve;
  wpos = 0.5 * (1 + tanh(v / vs));
  Fvisc = Fvp * vpos + Fvm * (v - vpos);
  Fcoul = (Fcp * wpos + Fcm * (1 - wpos)) * tanh(v / vs);
  Ffric = Fvisc + Fcoul;
  der(q) = v;
  M * der(v) = Fdrive - Ffric;
  y = q;
end BenchModel;
