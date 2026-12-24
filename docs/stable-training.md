> This is the preserved run 009 setup. The current launchers target [optimized self-play run 013](fastplay-training.md), which preserves the latest learner and the selection fix while skipping forced-root search. Historical runs remain preserved.

# Training stability fix — December 7, 2026

The regularized branch is `runs/irelia-stable-009`, on the external drive at `D:\RiftLab\runs\irelia-stable-009`. It continues from committed learner checkpoint **872**, retaining checkpoint **358** as its initial playing champion. Keep that drive connected. The original GPU run `irelia-gpu-008`, its numbered checkpoints and its Elo history remain preserved.

## Start, stop and view

From PowerShell in `C:\Users\Khang\Documents\ChatGPT\riftlab`:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_stable.py
```

This resumes the stable branch using eight CPU game workers, shared DirectML inference and GPU optimization. There is no wall-clock cutoff. It runs independently of ChatGPT. One trainer can hold a run at a time; a second launch reports the lock rather than starting duplicate training.

For the separate Elo evaluator, in another terminal:

```powershell
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-stable-009
```

Graceful stop requests:

```powershell
Set-Content runs/irelia-stable-009/STOP stop
Set-Content runs/irelia-stable-009/elo/STOP stop
```

The trainer stops after its committed iteration. The evaluator preserves completed pairs and resumes an unfinished batch next time. Rerun the corresponding command to resume. `--iterations N` optionally stops training at total checkpoint number N; omit it for continuous training.

Dashboard and simulator: [local Rift Lab](http://127.0.0.1:5175/#training). To start that server manually:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-stable-009 --port 5175
```

Stop an existing server on that port before replacing it.

## What the reanalysis found

Checkpoint 358 remained the original run's highest rated model after hundreds of additional iterations. Later checkpoints oscillated; the evidence supports a plateau with regressions, rather than a proven continuous decline.

The value head fit recent training outcomes almost perfectly, then assigned very confident probabilities to wrong outcomes in unseen games. Reproducing updates on CPU from the real parent checkpoint, optimizer state and sampling RNG reproduced the issue. The earlier CPU/GPU parity checks and replay audits did not implicate DirectML arithmetic or corrupted outcome labels.

The repeatable experiment in `research/value-generalization.json` averages hard-outcome NLL equally across games. Lower is better. It changes only the value targets inside the training loss, then scores both candidates on identical later game shards that never enter either update:

| Frozen update | Unseen shard | Original NLL | 10% value smoothing NLL |
| --- | --- | ---: | ---: |
| 846 | 847 | 0.838 | 0.560 |
| 846 | 848 | 0.644 | 0.473 |
| 862 | 863 | 0.893 | 0.561 |
| 862 | 864 | 1.179 | 0.711 |

Smoothing substantially improves this prediction-error measure, while slightly reducing classification accuracy in these samples. This is not evidence of improved Elo. These historical shards guided the setting choice and are not an untouched final strength test.

Reproduce the experiment without modifying a checkpoint:

```powershell
.\.venv-directml\Scripts\python.exe scripts/analyze_value_generalization.py
```

## What changes in this branch

The original rules, action encoding, MCTS, simulation budget, learning rate, replay window and optimizer are retained. The new `riftlab_stable` package has a separate source fingerprint, so the changed objective cannot silently resume the original run.

- **Value smoothing:** inside the loss, `[1, 0]` becomes `[0.95, 0.05]`. Stored terminal outcomes and policy targets remain exact and unchanged.
- **Whole-game validation:** three of the sixteen planned seeds per iteration are reserved using an outcome-independent hash. Every position from those games is excluded from both policy and value gradient updates. The assignment stays consistent while games remain in replay. Inherited games were already seen and are never advertised as validation.
- **Update guard:** with at least six reserved games available, compare hard-outcome, equally game-weighted NLL before and after the update. If it worsens by more than 0.02, restore the entire model and optimizer state. Attempted and retained update counts are recorded separately; sampling RNG advances even after rejection. Initial validation uses three games and is reported without an active rejection guard.
- **Retained champion:** self-play and browser play use an immutable numbered champion checkpoint. The learner continues from the latest original checkpoint with its optimizer, RNG state and verified recent replay preserved. The initial champion is the copied source-run Elo leader, checkpoint 358. Learner and actor iterations can differ.
- **Promotion evidence:** a challenger must score at least 55% over at least 128 fresh games against the incumbent, with both seats on each seed and a one-sided paired sign-test p-value at most 0.01. Split seed pairs abstain. The sign test concerns the probability of a positive paired score, not a confidence bound on mean win rate. The rule is applied repeatedly across candidates, so it is a conservative operating rule, not a family-wide statistical guarantee or proof of global strength.

Validation is a model-selection set reused within the replay window, not an independent final test. Fresh Elo games remain the strength check. The existing built-in random/prior evaluation reuses fixed diagnostic seeds and does not decide promotion.

The stable Elo service defaults to 64 seed pairs per opponent (128 games), rather than the old 16 pairs. It evaluates the current champion, the frozen initial learner control, and the current point-estimate leader when distinct; a random-action anchor is also included. This takes longer per batch. The point-estimate Elo leader (`models/best.pt`) and retained playing champion (`champion.json`, `models/champion.pt`) are distinct selections. Ratings use a new protocol pool and must not be compared numerically with the old pool as if jointly fitted.

## Files and checks

`migration.json` records the source checkpoint, preserved state, replay hashes and explicit objective change. `stability-ready.json` marks completed setup. Numbered checkpoints remain the source of truth; the champion manifest verifies their SHA-256 hashes. No historical checkpoint or training shard is overwritten by this transfer.

```powershell
.\.venv-directml\Scripts\python.exe scripts/verify_training.py --run runs/irelia-stable-009
.\.venv-directml\Scripts\python.exe -m unittest discover -s tests -p test_stability.py -v
```

The tests cover game isolation, non-mutating smoothing, exact optimizer rollback, DirectML update parity, promotion counts and thresholds, frozen-actor self-play, checkpoint continuation and simulator selection. This fixes a demonstrated calibration failure; competitive strength remains an experimental outcome to measure.

To intentionally resume the preserved original algorithm, use the legacy launcher explicitly: `.\.venv-directml\Scripts\python.exe scripts/train_gpu.py --run runs/irelia-gpu-008`. Stop the stable trainer first to avoid competing GPU jobs.
