within ;
model BenchModel "Silverbox: Duffing-type oscillator (per unit equivalent mass) with amplitude-dependent damping, input feedthrough and output channel skew"
  parameter String inputFile = "/work/data/train/train_u.txt" "Modelica text table with input u(N,2): time [s], u [V]";
  parameter Real y0 = 0 "First measured output sample of the record [V]";
  parameter Real dy0 = 0 "Rough initial slope (y[1]-y[0])/Ts [V/s]";
  Modelica.Blocks.Interfaces.RealOutput y "Simulated output V2 [V]";

  // Fitted parameters (output-error least squares on the full training split); equation per unit mass m = 1
  parameter Real w2(unit="1/s2") = 184256.63634911744 "Linear stiffness k1/m = omega0^2";
  parameter Real d(unit="1/s") = @d@ "Linear damping c/m";
  parameter Real dx2(unit="1/(V2.s)") = 95.35339478283201 "Amplitude-dependent damping c2/m (dissipation (d+dx2*x^2)*v^2)";
  parameter Real a2(unit="1/(V.s2)") = -12741.995129101791 "Quadratic stiffness k2/m (asymmetry)";
  parameter Real a3(unit="1/(V2.s2)") = 737123.4811657757 "Cubic (hardening) stiffness k3/m";
  parameter Real b(unit="1/s2") = 194048.14807057465 "Input gain (force per volt)/m";
  parameter Real f0(unit="V/s2") = -525.5864212004432 "Constant bias force/m (circuit DC offset)";
  parameter Real yoff(unit="V") = -0.0026579393131642534 "Output measurement offset";
  parameter Real cu(unit="1") = -0.0395883166259771 "Direct input-to-output feedthrough (crosstalk) gain";
  parameter Real tau(unit="s") = 9.64337187120385e-06 "Output channel timing skew (y += tau*dx/dt)";

  Modelica.Blocks.Sources.CombiTimeTable inputTable(
    tableOnFile = true, tableName = "u", fileName = inputFile, columns = {2},
    smoothness = Modelica.Blocks.Types.Smoothness.LinearSegments,
    extrapolation = Modelica.Blocks.Types.Extrapolation.HoldLastPoint) "Measured excitation V1, linearly interpolated";
  Real u(unit="V") "Input voltage";
  Real x(unit="V") "Oscillator 'displacement' (internal state, volts)";
  Real v(unit="V/s") "Oscillator 'velocity' dx/dt";
  Real Fin(unit="V/s2") "Input force per unit mass, b*u";
  Real Fd(unit="V/s2") "Damping force per unit mass";
  Real Fk(unit="V/s2") "Spring force per unit mass";
initial equation
  v = dy0;
  x = y0 - yoff - cu*u - tau*v;
equation
  u = inputTable.y[1];
  Fin = b*u;
  Fd = (d + dx2*x^2)*v;
  Fk = w2*x + a2*x^2 + a3*x^3;
  der(x) = v;
  der(v) = Fin + f0 - Fd - Fk;
  y = x + yoff + cu*u + tau*v;
end BenchModel;
