# Selection fix and champion 359 restart

This preserved branch, `runs/irelia-selection-012`, stopped at checkpoint **478**. The active launchers now target [optimized self-play run 013](fastplay-training.md). The explicit commands below target historical run 012.

Run 012 starts from **canonical champion 359** in run 011, preserving its neural weights and AdamW optimizer state exactly, including **64 inherited optimizer updates**. Run 011 stopped cleanly at checkpoint **478**; its checkpoints, trajectories and ratings remain preserved.

This experiment changes update selection first. The retained champion still generates self-play; each game still uses 16 MCTS simulations and full-game stochastic move selection. The card representation, greedy tie-breaking, rules, network architecture, learning rate and promotion requirements retain their run 011 behavior. Its independent Elo pool measures whether the selection change improves playing strength.

## Start, stop and view

In PowerShell, from `C:\Users\Khang\Documents\ChatGPT\riftlab`:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_selection.py --run runs/irelia-selection-012
```

This starts/resumes continuous DirectML training with eight local CPU game workers. Training runs independently of ChatGPT, without a wall-clock cutoff. A second launch reports a lock if the headless trainer is already running. Keep the external drive connected.

Start/resume the independent Elo process in a second terminal:

```powershell
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-selection-012
```

Graceful stops:

```powershell
Set-Content runs/irelia-selection-012/STOP stop
Set-Content runs/irelia-selection-012/elo/STOP stop
```

The trainer stops after a saved iteration; the rater saves completed pairs and can resume its unfinished batch. Rerun the corresponding launcher to resume. A console trainer also accepts Ctrl+C.

Open [the training dashboard](http://127.0.0.1:5175/#training) and select `irelia-selection-012`. The browser plays the retained champion, whose checkpoint can differ from the latest learner. To start the server manually, after stopping another server on that port:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-selection-012 --port 5175
```

Explicit trainer and rater commands:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_selection.py --run runs/irelia-selection-012 --workers 8
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-selection-012 --workers 2
```

## What selection changes

The old selector first checked after eight optimizer steps and ranked candidates using hard-outcome value loss plus policy cross-entropy. Value training uses softened targets, so training and selection rewarded different value objectives. Some updates also improved before step eight and then deteriorated.

Run 012 checks cumulative prefixes **1, 2, 4, 8, 16, 32 and 64**. It selects the lowest **smoothed value cross-entropy + policy cross-entropy** on the reserved whole-game bank. Each game has equal weight in validation. The smoothing matches value training: 10% smoothing maps a stored `[1, 0]` outcome to a temporary `[0.95, 0.05]` training/scoring target.

The unchanged baseline competes with every candidate. A candidate must also pass the existing separate safety limits: hard-outcome NLL no more than **0.02** above baseline, and policy CE no more than **0.01** above baseline. The chosen model and its matching optimizer state are restored together. Stored outcomes remain exact.

The dashboard reports both hard NLL and the selection score. A retained prefix can have slightly higher hard NLL while its smoothed selection score improves within the safety limit. `4 / 64 updates retained` means 64 updates were attempted, but only the weights and optimizer state after the first four were kept.

## Restart state and validation

- Champion 359's canonical architecture, neural weights and AdamW state are preserved exactly. Unlike the earlier representation migration, this transfer keeps the same interpretation of model inputs and actions.
- Training replay starts empty, and random-number state starts independently with seed **1203**. Checkpoint numbering starts at 359; the first new iteration is 360.
- Forty-eight previously reserved validation games are replay-verified and copied with the new provenance. They remain validation-only and are replaced by new reserved games as training proceeds.
- Training retains 16 games per iteration, 16 simulations, learning rate **0.0001**, maximum 64 attempted updates, three-iteration replay, three reserved games per iteration and 10% value smoothing.
- Self-play continues to use the retained champion, initially 359. This branch does not apply the proposed learner-actor refresh, larger search or opening-only temperature schedule.
- Champion replacement still requires fresh paired matches, the configured minimum score and the paired sign-test threshold. Better validation metrics or more accepted updates do not establish stronger play.

The investigation froze run 011 through checkpoint 474. Of four rejected updates replayed on CPU copies, shorter prefixes recovered two; aligned scoring plus shorter prefixes recovered three, with better metrics on later reserved games. These were targeted diagnostic cases, not a final strength test. The audit games informed the change, so confirmation requires fresh seeds. Evidence is in `research/plateau-review-2026-12-08/findings.json`.

## Verification

```powershell
.\.venv-directml\Scripts\python.exe -m unittest discover -s tests -p test_selection.py -v
.\.venv-directml\Scripts\python.exe scripts/verify_training.py --run runs/irelia-selection-012
```

Migration and verification artifacts record the source checkpoint, transferred state, reserved-game audit and source fingerprints. Run 012 has a separate selection provenance version; historical packages and runs retain their original interpretation. The [canonical representation guide](canonical-training.md) documents the inherited card/action encoding and DirectML duplicate-action gradient handling.

Release validation passed **242 Python tests**, **52 JavaScript tests** and the frontend build. Focused integration tests transferred a real optimizer and resumed two CPU iterations. Production GPU checkpoint **360** checked all seven prefixes and retained 64 updates; its 16 self-play games and **3,663 stored positions** passed independent replay, optimizer and RNG verification. All 12 evaluation games also replayed exactly. The optimizer counter reached **128**, including the 64 inherited updates. Source359 and transferred359 produced identical results on four fixed search comparisons. Evidence is saved in `research/selection-release-validation.json`, `research/selection-transfer-check.json` and the run's `verification.json`. Playing-strength improvement still requires fresh Elo matches.
