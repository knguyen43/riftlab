# Local self play workers

For an independent headless rating service, run `.\track-elo.cmd` alongside the trainer. It records Gregg-style Elo, charts progress and saves the strongest rated checkpoint. See [Elo setup and interpretation](elo.md).

For GPU updates and a shared batched inference model, see [GPU training](gpu-training.md). The accelerated launcher creates a separate execution branch and leaves the CPU farm and its remote workers available.

The local farm runs independent self-play games in spawned Python processes on this PC. One coordinator owns the optimizer, evaluation, run metrics and final checkpoints. Workers use identical fixed weights for an iteration. Every returned game is replayed before its observations, legal masks, chance keys and terminal targets are accepted.

This release uses zero-core's Python MCTS/network and Rift Lab's versioned HTTP job protocol. Native zero-farm worker integration requires the planned Rust game adapter.

## Start

From the Rift Lab directory in Command Prompt or PowerShell:

```powershell
python scripts/train_farm.py --workers 4
```

The default destination is `runs/irelia-farm-006`, using corrected engine 0.5. `train-farm.cmd --workers 4` is an equivalent Windows launcher. The loop runs independently of ChatGPT, with no wall-clock cutoff. Ctrl+C stops a foreground trainer. Running the same command resumes the compatible checkpoint, optimizer, RNG state and replay window. Completed games from an interrupted iteration are replay-checked and reused.

Training storage on this PC is **`D:\RiftLab\runs`** on the external drive. The project's `runs` folder is a Windows directory junction pointing there, so the existing local/remote launchers, checkpoint paths and dashboard commands continue to work. Keep the external drive connected as `D:` before starting or resuming training. The verified internal duplicate was removed after explicit approval, freeing about 4.49 GiB on `C:`. Migration evidence is recorded in `research/storage-transfer.json` and `research/internal-backup-cleanup.json`.

The serial `train_headless.py` runner uses its separate `irelia-cpu-006` directory. Avoid running both trainers simultaneously when comparing throughput.

For a detached background trainer, request a clean stop after its current iteration with `Set-Content runs/irelia-farm-006/STOP stop` in PowerShell. The coordinator removes this flag when stopping and closes its workers. Its standard output and errors are recorded in `runs/irelia-farm-006/trainer.stdout.log` and `trainer.stderr.log` when launched by this setup. Use the normal start command after it has stopped to resume in a terminal.

The December 5 correction requires fresh initialization. Runs `irelia-faq-004` and `irelia-farm-005` used skipped permanent/Equip costs; farm 005 stopped at checkpoint 418. Their checkpoints remain available as historical artifacts. **Do not use their weights or replay to initialize engine 0.5.**

For future experiments using weights already learned under the same corrected rules:

```powershell
python scripts/train_farm.py --run runs/irelia-experiment --workers 4 --init-from runs/irelia-farm-006
```

This reads the latest committed source checkpoint once and records its path, hash and iteration. It starts a new experiment with a fresh optimizer and empty replay window. It does not move or change the source run. The architecture must match; default runs use width 64 and two blocks. Superseded rules and mismatched feature/search/training inputs are rejected.

For a finite desired total, add `--iterations 20`. A fresh experiment can set `--run`, `--games`, `--simulations`, `--train-steps` and the other settings shown by `--help`. Saved algorithm settings cannot change on resume. Worker count may change between invocations; seed ordering keeps it separate from the learning algorithm. Each worker uses one PyTorch thread by default. More workers consume more memory and do not guarantee higher throughput.

## Inspect progress and play

`npm start` serves the existing training dashboard. Select the farm run there. It shows worker count and completed job progress, followed by committed iteration metrics. The first checkpoint appears only after optimization and evaluation finish.

To play the farm checkpoint, start the server against its run:

```powershell
python -m riftbound_zero.server --run runs/irelia-farm-006 --port 5175
```

Open `http://127.0.0.1:5175/#ai`. Port 5175 allows this server to coexist with an existing server on 5174. Restart an older server process to load the new farm-aware API code.

## Recorded artifacts

Permanent model, data, records, evaluation, configuration and summary files use the reference formats with additional farm provenance. The farm source hash is checked separately from unchanged rules/search/network/reference-trainer inputs. Existing reference checkpoints retain their fingerprints.

Per-game working files live under `farm/iter_NNNN/job_NNNN`. A result is published by writing its checksummed manifest last. Uncommitted completed jobs survive interruption. After the permanent checkpoint, shard and canonical records are committed, duplicate worker data and input weights are pruned. Small result manifests remain. Failed, partial and capped games supply no terminal targets. A broken worker fails the iteration instead of silently creating a result.

Workers may finish out of order, but records and training rows are assembled in game-seed order before optimization. Only the parent commits checkpoints. Evaluation remains serial in this release.

The launcher installs a Windows JSON storage adapter that retries transient sharing conflicts during atomic file replacement. Dashboard progress is optional: a persistent progress-file error logs once and training continues. Critical configuration, summary and evaluation JSON still fail visibly if retries are exhausted. This storage-only adapter preserves the fingerprinted game, learning code and farm package, so existing runs and cached games remain compatible. Its source hash and policy are recorded in `farm/io-runtime.json` on startup.

Replay verifies game consistency and target shape. It does not prove that a valid policy distribution was generated by the requested MCTS search. This release uses trusted local processes.

## Benchmark and verify

```powershell
python scripts/benchmark_farm.py --games 4 --workers 2 --profile
python scripts/verify_training.py --run runs/irelia-farm-006
python -m unittest discover -s tests -p test_farm.py -v
```

The benchmark plays identical seeded games through the serial reference and parallel pool, requiring identical traces, observations, legal-action policies and outcomes. It records cold and warm timings in `research/farm-benchmark.json`. Parallel wall time includes compression, transport and replay validation. The optional profile is a separate serial game excluded from speed comparisons. It performs no optimizer updates.

The historical December 4, 2026 engine-0.4 measurement on this PC used four identical games, 776 decisions, 16 simulations per decision, and the width-64 two-block model. It predates the payment correction and is not a current-engine performance claim:

| Execution | Wall time | Self-play speedup |
| --- | ---: | ---: |
| Serial reference | 44.765 s | 1.00x |
| Two workers including startup | 32.735 s | 1.37x |
| Two persistent workers | 34.079 s | 1.31x |

The desktop workload was uncontrolled; the small warm trial was slower than the cold one. These numbers measure self-play execution including replay checks, not total training throughput or playing strength. All three runs produced the same result digest. Full release checks are recorded in `research/farm-validation.json`: 165 Python tests, 25 JavaScript tests, a bounded real training/checkpoint/replay/API check, extracted-bundle compatibility, and loopback remote-worker tests. No physical second PC was connected during validation.

Native Rust batching, GPU inference and Stew-style specialist distillation remain separate extensions. Remote PC support uses the same validated job format when enabled.

## Add remote PCs

Ready files: [worker ZIP](../output/worker/riftlab-worker.zip) and [complete Windows instructions](../output/worker/WORKER-README.txt). The bundle matches engine 0.5 and run 006. Preparing the bundle does not start training.

Your trainer's active Ethernet 3 address is **10.0.0.121**. Other PCs on the same home network connect to **http://10.0.0.121:5176**. If the router later changes this address, check `ipconfig` on the trainer and update the worker command. PCs outside this network need a reachable trusted VPN address.

On the trainer PC, enable the coordinator on a private LAN interface:

```powershell
python scripts/train_farm.py --workers 2 --remote-host 0.0.0.0 --remote-port 5176
```

The provided `start-remote-farm.cmd` launcher resumes run 006 with four local workers plus remote workers. From the project folder, run `.\start-remote-farm.cmd` in PowerShell. Use `.\start-remote-farm.cmd --workers 0` for remote-only self-play. These commands start training; keep the terminal open.

The Python command uses two local workers; the `.cmd` launcher uses four. Both let other PCs claim remaining jobs. Stop an existing local trainer with Ctrl+C before switching to either remote-enabled command; the same run resumes. A token file is generated at `runs/irelia-farm-006/farm/token.txt`. Copy that file privately to each worker PC. The token is never printed or included in the worker ZIP. Allow this port on the Windows private-network firewall when prompted. The built-in service uses HTTP: use a trusted private LAN or VPN and do not forward this port directly to the public internet.

Create the portable source bundle on the trainer:

```powershell
python scripts/package_farm_worker.py
```

Copy `output/worker/riftlab-worker.zip` to another PC and extract it into a separate folder. Install 64-bit Python 3.10.11 and Git, then run `.\setup-worker.cmd` in PowerShell. This creates an isolated `.venv`, installs matching CPU packages and downloads the pinned public zero-core checkout. Use `.\setup-worker.cmd "C:\Path\To\python.exe"` if `python` selects a different interpreter. The bundle contains code and versioned rule/card inputs, with no runs, credentials or trained weights.

Put the copied private `token.txt` file in the extracted worker folder. From that folder on the worker PC:

```powershell
.\start-worker.cmd --coordinator http://10.0.0.121:5176 --workers 2
```

This reads `token.txt` from the worker folder; use `--token-file "C:\Path\To\token.txt"` if you saved it elsewhere. The client downloads fixed checkpoint bytes, checks their hash, checks source/runtime compatibility, runs a small inference self-test, and executes games on that PC's CPU. It sends compressed game records back for replay validation. It needs no ChatGPT session or API key. Ctrl+C stops it. `--name` changes its recorded machine label; `--cache` changes its private working directory.

For an interactive launch, run `.\start-worker.cmd` and enter `10.0.0.121` when prompted. It defaults to two CPU processes. `.\check-worker.cmd` checks package hashes, runtime, pinned zero-core and the intended trainer provenance without contacting the coordinator or starting jobs. For advanced worker options such as `--name` and `--cache`, invoke `.\.venv\Scripts\python.exe scripts/farm_worker.py` directly with the original CLI arguments.

To check that the worker PC can reach the running coordinator, run this in its PowerShell:

```powershell
Test-NetConnection 10.0.0.121 -Port 5176
```

The worker prints `Playing job ...` when it receives a game and `Accepted result ...` after the trainer accepts it. Idle time during central optimization/evaluation is normal. Stop the worker terminals as well as the trainer terminal with Ctrl+C; stopping the trainer alone leaves clients retrying. These launchers were checked in an extracted folder with spaces in its path, with six passing loopback remote tests. A physical second PC and its network/firewall setup have not been tested here.

Remote leases receive heartbeats. Disconnected jobs return to the queue after 90 seconds by default; another worker can complete them. Stale or duplicate uploads cannot replace accepted work. Game identity and canonical row ordering remain independent of which PC completes a job. A PC with different Python, PyTorch, NumPy, rules or farm source is refused; rebuild and redistribute the ZIP after changing source.

To use remote PCs for all self-play, set `--workers 0` on the trainer along with `--remote-port`. Optimization and evaluation still run centrally. Turning remote mode on or off, or changing worker counts, is allowed when restarting a compatible farm run. The coordinator is not started in local-only mode.
