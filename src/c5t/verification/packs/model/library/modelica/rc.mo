within ;
model rc "Series RC circuit charged by a voltage step at t = 0, capacitor empty at start"
  parameter Modelica.Units.SI.Resistance R = 10e3 "Resistance";
  parameter Modelica.Units.SI.Capacitance C = 100e-6 "Capacitance";
  parameter Modelica.Units.SI.Voltage V = 1 "Step voltage";
  Modelica.Electrical.Analog.Sources.ConstantVoltage source(V = V);
  Modelica.Electrical.Analog.Basic.Resistor resistor(R = R);
  Modelica.Electrical.Analog.Basic.Capacitor capacitor(C = C, v(start = 0, fixed = true));
  Modelica.Electrical.Analog.Basic.Ground ground;
  output Modelica.Units.SI.Voltage v_c = capacitor.v "Capacitor voltage";
equation
  connect(source.p, resistor.p);
  connect(resistor.n, capacitor.p);
  connect(capacitor.n, source.n);
  connect(source.n, ground.p);
end rc;
