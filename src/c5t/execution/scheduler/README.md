# c5t scheduler

Where each local model job runs, within what the PC really has (RTX 5060 8 GB; RAM measured).

- `probe.py`: GPU name and MiB from nvidia-smi, RAM, CPUs. Unknown stays unknown.
- `budget.py`: weights + KV cache (quantized) + compute buffer per model; tev1 resident, embedder on CPU, one worker slot.
- `queue.py`: one GPU worker slot, CPU fallback where a job allows it, the rest wait by priority.
- `args.py`: llama-server command lines (flags checked against its README).
- `config.py`, `sched.example.toml`: the models, with values to measure on the PC.

On the PC: `c5t-sched probe`, fill `sched.toml` from it (and nvidia-smi before/after tev1 starts), then `c5t-sched plan`.
