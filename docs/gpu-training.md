# GPU training and batched self-play

The current setup uses **`irelia-matchplay-014`**, preserving learner490 and its full training/Elo history. It evaluates2 random games and8 against the previous network each iteration. Elo schedules16 random games and160 per prior checkpoint, with network opponents first. Start or resume with `.\train-gpu.cmd`; start the rater with `.\track-gpu-elo.cmd`. Both run without ChatGPT or a time cutoff. See the **[current setup guide](matchplay-training.md)**.

The execution-only GPU implementation and original branch are documented below. Its explicit legacy commands still work; they do not apply the stability fix.

This PC has an **AMD Radeon RX 5700 XT**. The Windows GPU environment uses Microsoft's **DirectML** backend, rather than NVIDIA CUDA. CPU game workers run the same rules and zero-core MCTS; one shared model evaluates their leaf requests in batches on the GPU. Network optimization also runs on the GPU. The original CPU engine/trainer/farm sources are unchanged.

## Install once

From PowerShell in the project directory:

```powershell
.\setup-gpu.cmd
```

This installs a separate `.venv-directml` environment with Python 3.10, PyTorch 2.4.1, NumPy 1.26.4 and torch-directml 0.2.5.dev240914. The existing CPU environment remains independent. The `+cpu` suffix on this PyTorch wheel is expected: DirectML provides GPU execution through the `privateuseone` device rather than PyTorch's CUDA backend.

Microsoft documents DirectML training/inference on DirectX 12 GPUs: [official setup guide](https://learn.microsoft.com/en-us/windows/ai/directml/gpu-pytorch-windows).

## Start or resume GPU training

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_gpu.py
```

Defaults: run `runs/irelia-gpu-008`, eight CPU game processes, one shared DirectML model, maximum inference batch 64, and up to 0.25 ms waiting to combine ready requests. Actual batches depend on how many games reach a neural evaluation together. No wall-clock cutoff is applied. Training continues until stopped.

On first launch, the launcher creates a separate execution-only continuation of the latest committed checkpoint in `runs/irelia-farm-006`. It preserves:

- Model parameters exactly.
- AdamW optimizer tensors and step counters.
- Python, NumPy and PyTorch RNG state.
- The recent replay window, after replaying every observation, legal mask, revelation and terminal training label.
- A copy of the source run's strongest rated checkpoint as an evaluation reference, when available.

The new run continues the source checkpoint numbering. It does **not** restart from untrained weights. Transferred data is explicitly resealed with the GPU execution provenance; `migration.json` records source/target fingerprints and shard hashes. Historical CPU metrics remain with the CPU run, and new metrics describe new training on this execution branch.

The source CPU run and its Elo ladder are preserved. The GPU launcher does not stop another trainer automatically. To avoid running two training jobs, stop the CPU trainer with Ctrl+C in its terminal, or request its normal committed-iteration stop before starting the GPU trainer:

```powershell
Set-Content runs/irelia-farm-006/STOP stop
```

Let that trainer finish its current iteration and exit before switching. A running CPU Elo evaluator has its own separate `elo/STOP` flag.

The original GPU branch, `irelia-gpu-008`, continues from CPU checkpoint **414**, preserving optimizer/RNG state and verified replay data. The earlier `irelia-gpu-007` validation branch remains saved at checkpoint 370. Resuming the active branch continues its own state; it does not pull subsequent CPU checkpoints automatically. To transfer newer CPU state later, use a new destination with `--run runs/my-new-gpu-run --fork-from runs/irelia-farm-006`.

For a different destination/source:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_gpu.py --run runs/my-gpu-run --fork-from runs/irelia-farm-006 --workers 8
```

Source and destination must be sibling run directories. The destination must be new; completed transfers are atomically published from a checked staging directory. Incomplete or rejected transfers retain their staging evidence and never replace the source run. Resume uses the destination's saved settings and state. Engine/deck/search changes are rejected; this transfer permits an explicitly recorded runtime/device change only.

## Stop and resume

Ctrl+C stops the GPU trainer and preserves committed checkpoints and completed cached games. A graceful stop at an iteration boundary:

```powershell
Set-Content runs/irelia-gpu-008/STOP stop
```

Rerun `.\.venv-directml\Scripts\python.exe scripts/train_gpu.py` to resume. `--iterations N` is an optional **total checkpoint-number target**, including the source numbering; omit it for continuous training.

## Elo and browser

Use a second terminal for the GPU branch's independent rating service:

```powershell
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-gpu-008
```

It uses the matching isolated runtime and a separate rating pool. CPU-run ratings are retained, not merged across execution protocols. The transferred reference checkpoint can be an opponent in the first new rating batch. See [Elo setup](elo.md) for counts, uncertainty, stop flags and strongest-checkpoint selection.

To serve browser play from the GPU branch:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-gpu-008 --port 5175
```

Stop the existing server on that port before replacing it. Browser game search uses CPU inference at its small interactive budget; the **training pool** uses shared GPU inference. The training dashboard lists saved runs and identifies their compute backend. An existing CPU server can show GPU-run metrics, but loading a GPU-run checkpoint for play requires its matching runtime.

## Benchmark before choosing a backend

On this PC, the December 6 validation measured:

| Concurrent games / workers | CPU self-play | DirectML self-play | GPU speedup |
| --- | ---: | ---: | ---: |
| 8 / 8, 0.25 ms batching wait | 33.17 s | 41.50 s | 0.80x |
| 16 / 16, 1 ms batching wait | 43.08 s | 117.00 s | 0.37x |

The 16-game comparison performed exactly 4,333 decisions and 68,698 neural calls on each route. These were single trials while other training/evaluation jobs were running, not controlled hardware benchmarks. Both routes completed all games and passed replay validation. GPU prediction differences were below 0.000001; after eight real-target training updates the largest parameter difference was about 0.00000104. Results are saved in `research/gpu-benchmark.json` and `research/gpu-benchmark-16.json`.

**GPU run `irelia-gpu-008` is the preserved original-objective branch. The regularized successor is `irelia-stable-009`.** CPU run `irelia-farm-006` is stopped at checkpoint 414; its Elo history remains saved. The earlier GPU validation run `irelia-gpu-007` is stopped at checkpoint 370. Both benchmarked GPU configurations were slower than CPU at equal worker counts; those measurements remain below for reference.

GPU support does not guarantee higher throughput for the current small width-64 network. DirectML dispatch, data transfer and batching overhead can outweigh faster matrix math. Do not assume that more workers or a GPU automatically help.

Reproduce the benchmark in the isolated environment:

```powershell
.\.venv-directml\Scripts\python.exe scripts/benchmark_acceleration.py --backend directml --games 8 --workers 8
```

It checks batch sizes 1–128 against CPU predictions, tests eight real-target optimizer updates against CPU, and compares complete replay-validated self-play games with the same initial weights, seed schedule and simulation budget. Floating-point differences can alter game paths. The report records device/runtime, batch sizes, timing and parity errors; the machine's other workloads also affect timing. Larger experiments can use `--games 16 --workers 16 --wait-ms 1 --output research/gpu-benchmark-16.json`.

The adapter uses float32 and explicitly records cross-device rounding. DirectML can replace Parameter objects during device transfers; optimizer references and state keys follow those replacements. Its AdamW tensor formula avoids the backend's unsupported `lerp` CPU fallback. Missing devices, stale checkpoint generations, non-finite predictions and stalled inference fail explicitly.

GPU mode currently batches **local** game workers. The existing CPU remote-worker farm remains available through the CPU launcher. No GPU driver changes, clock changes or external services are required.
