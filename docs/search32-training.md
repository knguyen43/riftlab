# Continuous learner updates and the actor experiment

The default training run is `runs/irelia-learner-020`, stored on the external drive at `D:\RiftLab\runs\irelia-learner-020`. It continues from run 019 checkpoint **897**. Run 019 remains stopped and unchanged. `runs/irelia-actor-021` is an isolated experiment initialized from the exact same checkpoint, Adam state, RNG, replay and validation bank.

The production continuation removes validation-based optimizer rollback. Every completed finite update is kept. Fresh and historical validation remain excluded from training and are measured before and after optimization; worsening validation loss does not reject an update. Non-finite loss/gradients/parameters/Adam state, engine failures, incompatible checkpoints and corrupt data still stop training before a bad checkpoint is committed.

The current batch is **32 self-play games: 26 training games and 6 fresh validation games**. Settings remain **256 optimizer steps**, **batch 64**, **32 simulations**, **10% root noise**, **16 self-play workers** and **2 Elo workers**. Learning rate, temperature, three-iteration replay window, hard outcome labels and champion-promotion thresholds are unchanged. Production still generates self-play with the retained champion.

The budget transition finishes the active 128-game iteration before switching. `runs/irelia-learner-020/budget-change/status.json` records its progress; `learner-budget-ready.json` records the exact checkpoint boundary. Earlier games keep their original reservations. Neural weights, Adam/RNG state, replay files and the existing Elo pool are preserved.

## Start or resume

Run from PowerShell in the workspace, in separate terminals:

```powershell
.\train-gpu.cmd
.\track-gpu-elo.cmd
```

Locks prevent duplicate processes. Use existing jobs when they are already running. Training and the Elo watcher are continuous without a wall-clock cutoff. The experiment is bounded and can finish without ChatGPT monitoring or API calls. To launch independently of the desktop app, use PowerShell windows you open yourself from Windows and keep those windows open. Keep the PC awake and the external drive connected.

The dashboard is [training dashboard](http://127.0.0.1:5175/#training). Refresh and select `irelia-learner-020`. The Play page still uses the retained champion until the normal Elo promotion succeeds.

## Update and data accounting

The dashboard shows **updates applied** for the new recipe; older history keeps its original **updates retained** label. Validation is labeled **monitoring**, not accepted/rejected. Per-iteration `training.data_usage` records new eligible training positions, replay positions, sampled presentations, actually sampled unique positions and presentations per new position. Sampling uses the original RNG stream; repeated presentations are not called unique positions.

Historical reservations retain their original batch sizes. Three games per iteration were reserved through 894; 24 were reserved in the subsequent 128-game batches. After the recorded budget boundary, each 32-game batch reserves 6 and contributes 26 training games. Reserved games stay excluded throughout replay, including mixed replay windows containing both batch sizes. Historical diagnostic manifests are saved before every update as `validation/before_iter_NNNN.json` so frozen audits can reconstruct the exact prior bank.

## Sequential actor experiment

This pilot has finished. Its original 128-game recipe and results remain archived; it is not restarted with the smaller production batches. The campaign used the common parent 897 and compared checkpoints 899 after two new training iterations per arm:

1. Production 020 trains normally with all finite updates and champion-generated self-play.
2. Once the bounded control checkpoint exists, the campaign requests a saved-boundary pause. If the next iteration already started, it is allowed to finish; the compared checkpoint remains 899.
3. Elo is paused with recorded pairs and unfinished plans retained. Frozen CPU audits measure 128/256/512/1024-step reuse and leaf-view critic differences. They do not change production settings or enable root-view search.
4. Arm 021 trains two iterations with **latest-learner-generated self-play**. Each iteration uses one immutable model snapshot. Every final game record identifies its actor iteration, kind and weights hash. Only one 16-worker training pool runs at a time.
5. Production 020 resumes. The two fixed 899 checkpoints play **64 fresh seed pairs /128 games** at 32 simulations using two evaluation workers. Routine Elo remains paused during this comparison to avoid a second evaluation pool.
6. Elo resumes. The campaign writes `experiments/latest-actor/report.json`, with paired results/uncertainty, both arms' measured training time, sample usage and search work.

The pilot does not automatically adopt the latest-learner recipe or promote an experimental champion. Fixed game/update budgets do not guarantee identical wall time or simulations: the report includes measured work rather than claiming an exactly matched time budget. Loss audits do not prove stronger play, and observer-value differences do not identify which estimate is correct.

Progress and logs live under `runs/irelia-learner-020/experiments/latest-actor`. `status.json` names the current phase; `comparison/summary.json` reports actual played pairs. A completed campaign is idempotent. An interrupted comparison retains completed pairs for resume. A manually stopped production trainer is not restarted unless the campaign owns its pause; after restoring production, that ownership is released.

## Elo and quick checks

Routine Elo remains four fresh seed pairs against random and four against the retained champion:16 games every 16 committed iterations. Promising candidates receive confirmation up to the existing minimum 128 head-to-head games. Promotion still requires at least 55% score and paired one-sided sign-test p<=0.01. Existing 32-simulation Elo history is preserved; incompatible pools are never mixed. Experiment arms with the same iteration number are compared as separate labeled models, not imported as conflicting Elo IDs.

The dashboard's random/prior quick checks allow up to 2/8 games per iteration. Identical-weight self-comparisons are skipped. Other checks are reused only for identical candidate/opponent weights, seeds, simulations, limits and rules/inference provenance. Skips have zero new attempted/scored games, with any old score shown only as a reference. Changed weights usually need new checks. None of these evaluation games enter gradient training.

## Stop safely

```powershell
.\stop-learner.cmd
```

This requests saved-boundary stops for production, the candidate, Elo and the independent comparison. It also sets `CANCEL` and `NO_RESUME` for the campaign and any pending budget transition so neither can restart training afterwards. In-flight training finishes its current iteration; checkpoints, cached work and completed comparison pairs remain saved.

To resume after a full manual stop, first remove only the named control flags, then use the start commands above:

```powershell
Remove-Item -LiteralPath @(
    'runs/irelia-learner-020/STOP',
    'runs/irelia-learner-020/elo/STOP',
    'runs/irelia-actor-021/STOP',
    'runs/irelia-actor-021/elo/STOP',
    'runs/irelia-learner-020/experiments/latest-actor/CANCEL',
    'runs/irelia-learner-020/experiments/latest-actor/NO_RESUME',
    'runs/irelia-learner-020/experiments/latest-actor/comparison/STOP',
    'runs/irelia-learner-020/budget-change/CANCEL',
    'runs/irelia-learner-020/budget-change/NO_RESUME'
) -ErrorAction SilentlyContinue
```

Never edit a running recipe's pinned sources. Controller hashes and source archives, original reservation metadata, byte-copy manifests and replay verification are retained in each continuation. The old 16-game worker benchmark remains disabled for this setup.

`train-gpu.cmd` automatically selects the budget-aware launcher after the switch. The old learner launcher is deliberately blocked because it cannot preserve both historical validation counts. The new launcher's pinned sources are `scripts/learner_budget.py` and `scripts/train_learner_budget.py`.

## Phase timing and parallel quick checks

When `efficient-ready.json` exists, `train-gpu.cmd` starts `scripts/train_efficient.py`. The readiness file records the selected self-play backend, worker count for quick checks, optimizer backend and benchmark report. The independent Elo tracker still uses `track-gpu-elo.cmd`.

For run 020 after checkpoint 1681, four CPU workers run quick checks at checkpoint numbers divisible by four. The first is 1684. Each scheduled check allows two games against random and eight against the previous network. Existing cache and identical-weight skip rules still apply. Intervening checkpoints record zero new quick games. Each worker plays from a fixed weight snapshot, and the coordinator scores complete seat pairs. The independent Elo schedule continues as before. Training replay contains self-play games only.

Open **Training → Iteration timing → Time by phase** for the latest report. The same data is in `runs/irelia-learner-020/latest-timing.json` and the per-iteration files in `timing/`. Exclusive times add to coordinator wall time. Self-play includes game collection and replay verification. Optimizer time covers the training call. Validation, quick checks and checkpoint writes have separate timers. Process startup, the independent Elo tracker and writing the timing report itself are outside this measurement.

To repeat the hardware comparison, stop training and Elo at a committed boundary. Use a fresh output directory for each benchmark.

```powershell
.\.venv-directml\Scripts\python.exe scripts\benchmark_runtime.py --run runs/irelia-learner-020 --output research/runtime-benchmark-repeat --workers 16 --games-per-batch 16 --batches-per-route 2
```

The benchmark runs each set of deals on both routes, reverses their order for the second set, and reports warm-up separately. See `summary.json` for full-game throughput and trace agreement, and `network.json` for neural inference latency by batch size.

On this PC, the December 15 benchmark measured 152.10 seconds for local CPU self-play and 186.26 seconds for shared DirectML across the same 32 games per route. All 32 trajectories, 7,290 decisions and 159,296 performed simulations matched. The selected runtime uses local CPU inference for the 16 actors and retains DirectML for optimizer updates. [Frozen benchmark results](../research/runtime-benchmark-2026-12-15/summary.json)
