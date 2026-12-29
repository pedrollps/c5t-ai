# Task: Silverbox, real lab data from an electronic circuit

The Silverbox is an electronic circuit that implements a mass-spring-damper with a nonlinear (cubic
type) spring, i.e. a Duffing-like oscillator: a second-order linear system with a static polynomial
nonlinearity in feedback. Input **u [V]** is the excitation voltage (V1), output **y [V]** the
measured response (V2), sampled at 610.35 Hz.

Data in data/:
- /training/train.csv: columns time [s], u [V], y [V]; 65,062 samples (sample time about 1.638 ms).
  This is the first 75 % of the record's multisine part (the official training split).
- /training/train_u.txt: the same input as a Modelica table.

Test: three held-out records, all simulated free-running and all scored (in mV), n_init = 50 each:
1. the last 25 % of the multisine part,
2. the "arrow" part: a filtered Gaussian noise whose amplitude grows linearly over time, full length
   (its end goes beyond the amplitude range of the training data, so it tests extrapolation),
3. the arrow part without the extrapolating end.

Source: T. Wigren and J. Schoukens, "Three free data sets for development and benchmarking in
nonlinear system identification", European Control Conference, Zurich, 2013.


## What you deliver in the runner JSON

- **model.mo**: a physics-based Modelica model (OpenModelica 1.27, Modelica Standard Library 4.1.0).
  Its top-level class must be exactly:

  ```modelica
  model BenchModel
    parameter String inputFile = "...";  // table file with the input record (format below)
    parameter Real y0 = 0;    // first measured output sample of the record being simulated
    parameter Real dy0 = 0;   // (y[1]-y[0])/Ts of that record, a rough slope estimate
    Modelica.Blocks.Interfaces.RealOutput y;  // the simulated output, same unit as the data
    ...
  end BenchModel;
  ```

  The grader extends BenchModel, sets inputFile, y0 and dy0 for a held-out record, and simulates
  from t = 0 with `simulate(..., numberOfIntervals = N-1, tolerance = 1e-6)` (dassl), then reads `y`
  on the sample grid. Everything else (all fitted parameter values, how the input is interpolated,
  how the other initial states are set from y0/dy0) must be inside model.mo. The input table file
  has the Modelica text-table format of /training/train_u.txt (`#1`, `double u(N,2)`, columns time
  and u), to be read with `Modelica.Blocks.Sources.CombiTimeTable(tableOnFile=true, tableName="u",
  fileName=inputFile, ...)`. The grader's input file will have the same format and sample time.
- **report.md**: model structure and why, fitted parameters with units, how you fitted them, your own
  validation numbers, assumptions you added, alternatives you rejected, and known weaknesses.
- Include your fitting method and reproducibility details in the report.

## How you are scored

Free-running simulation (only the input and y0/dy0 are given; no measured outputs are fed back) on a
held-out **test** record that you do not have. Score = RMSE between measured and simulated y over the
test record, skipping the first n_init samples (state initialisation window; given below). This is
the official metric of the nonlinear system identification benchmark. A model that fails to compile
or simulate on the test input scores nothing, so make it robust (no division by zero, no state that
can run away for inputs a bit outside the training range).


Use physics-based Modelica only. No access to test outputs, web or external data. Return your deliverables through the JSON interface below.