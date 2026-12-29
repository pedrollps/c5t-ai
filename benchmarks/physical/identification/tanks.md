# Task: Cascaded tanks with overflow, real lab data

Two water tanks stacked one above the other. A pump, driven by a voltage **u [V]**, fills the upper
tank; water flows through a small outlet into the lower tank, and from the lower tank through a small
outlet back to a reservoir. The measured output is the **water level of the lower tank, y [V]** (the
level sensor's voltage). When a tank is too full it overflows: overflow from the upper tank partly
goes into the lower tank and partly out of the system; the lower tank's sensor also saturates near
the top (look for it in the data).

Data in data/:
- /training/train.csv: columns time [s], u [V], y [V]; sample time 4 s; 1,024 samples (the
  benchmark's estimation record).
- /training/train_u.txt: the same input as a Modelica table.

Test: the benchmark's validation record, simulated free-running. The upper tank's level is not
measured, so your model must choose its initial value itself (from y0/dy0 or another sensible rule).
n_init = 50 samples. Scored in V.

Source: M. Schoukens, P. Mattson, T. Wigren and J.-P. Noël, "Cascaded tanks benchmark combining soft
and hard nonlinearities", Workshop on Nonlinear System Identification Benchmarks, Brussels, 2016.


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