// Cascaded tanks with overflow: physics-based grey-box model (mass balance + outlet laws).
model BenchModel
  "Two cascaded tanks fed by a pump; upper/lower overflow; lower-tank level sensor saturating at 10 V"
  parameter String inputFile = "/work/data/train/train_u.txt" "Table file with the input u [V]";
  parameter Real y0 = 5.20500495918 "First measured output sample [V]";
  parameter Real dy0 = 0.0025940337225 "(y[1]-y[0])/Ts of the record [V/s]";
  Modelica.Blocks.Interfaces.RealOutput y "Simulated lower-tank sensor voltage [V]";

  // Geometry (normalisation, not fitted): levels are in sensor volts; areas convert to volume.
  parameter Real A1(unit="m3/V") = 1.0 "Upper tank volume per level-volt (normalisation)";
  parameter Real A2(unit="m3/V") = 1.0 "Lower tank volume per level-volt (identical tanks assumed)";
  // Fitted parameters
  parameter Real cp(unit="m3/(s.V)") = @cp@ "Pump flow gain, q_in = cp*u";
  parameter Real c12 = 0.006407210360012112 "Upper outlet coefficient [m3/s per V^a1]";
  parameter Real a1 = 1.0 "Upper outlet exponent (1 = laminar outlet, fixed)";
  parameter Real c2 = 0.13720770862777473 "Lower outlet coefficient [m3/s per V^a2]";
  parameter Real a2 = 0.21307180975114265 "Lower outlet effective exponent (incl. uncalibrated sensor)";
  parameter Real h1max(unit="V") = 33.02113246334911 "Upper tank overflow level";
  parameter Real alpha = 0.581308040431444 "Fraction of upper-tank overflow falling into lower tank";
  parameter Real h2max(unit="V") = 8.158652258031983 "Lower tank overflow level (head above outlet)";
  parameter Real yoff(unit="V") = 1.842336155681636 "Sensor reading at zero head above the lower outlet (uncalibrated sensor offset)";
  // Fixed modelling constants
  parameter Real ysat(unit="V") = 10.0 "Level sensor saturation (seen in data)";
  parameter Real kov(unit="1/s") = 0.5 "Overflow spill stiffness (near-hard limit)";
  parameter Real eps(unit="V") = 1e-3 "Smoothing width of max(.,0)";
  parameter Real h1_start(unit="V") = min(max(((A2*dy0 + c2*sp(y0 - yoff, eps)^a2)/c12)^(1/a1), 0), h1max)
    "Upper level at t=0 from quasi-steady lower-tank balance: q12 = A2*dy0 + q2(y0)";

  Modelica.Blocks.Sources.CombiTimeTable uTab(tableOnFile=true, tableName="u", fileName=inputFile,
    columns={2}, smoothness=Modelica.Blocks.Types.Smoothness.LinearSegments,
    extrapolation=Modelica.Blocks.Types.Extrapolation.HoldLastPoint);

  Real h1(start=h1_start, fixed=true) "Upper tank level [V-equivalent]";
  Real h2(start=y0 - yoff, fixed=true) "Lower tank head above its outlet [V]";
  Real u "Pump voltage [V]";
  Real qin(unit="m3/s") "Pump inflow";
  Real q12(unit="m3/s") "Upper outlet flow into lower tank";
  Real q2(unit="m3/s") "Lower outlet flow to reservoir";
  Real qov1(unit="m3/s") "Upper tank overflow (total)";
  Real qov1_lost(unit="m3/s") "Part of upper overflow going straight to reservoir";
  Real qov2(unit="m3/s") "Lower tank overflow to reservoir";
  Real V1(unit="m3") "Stored volume, upper tank";
  Real V2(unit="m3") "Stored volume, lower tank";

  function sp "Smooth max(x,0)"
    input Real x;
    input Real e;
    output Real z;
  algorithm
    z := 0.5*(x + sqrt(x*x + e*e));
  end sp;
equation
  u = uTab.y[1];
  qin = cp*sp(u, eps);
  q12 = c12*sp(h1, eps)^a1;
  q2 = c2*sp(h2, eps)^a2;
  qov1 = kov*A1*sp(h1 - h1max, eps);
  qov1_lost = (1 - alpha)*qov1;
  qov2 = kov*A2*sp(h2 - h2max, eps);
  V1 = A1*h1;
  V2 = A2*h2;
  der(V1) = qin - q12 - qov1;
  der(V2) = q12 + alpha*qov1 - q2 - qov2;
  y = noEvent(min(h2 + yoff, ysat));
end BenchModel;
