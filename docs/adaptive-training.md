# Adaptive training — December 7, 2026

This historical branch, `runs/irelia-adaptive-010`, stopped at checkpoint **1099** and remains preserved at `D:\RiftLab\runs\irelia-adaptive-010`. The active branch is [optimized self-play run 013](fastplay-training.md). The commands below explicitly target historical run 010; the default launchers now target run 013.

Run 010 continued from learner checkpoint **980**, preserving its weights, AdamW moments/counters and all three RNG states. Its learning rate and update selection were explicitly changed in a separate provenance version. Run 009 and all its checkpoints remain available.

## Start, stop and view

From `C:\Users\Khang\Documents\ChatGPT\riftlab` in PowerShell:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_adaptive.py --run runs/irelia-adaptive-010
```

This resumes continuous DirectML GPU training with eight CPU game workers. It runs independently of ChatGPT, without a wall-clock cutoff. A second launch reports a lock if the headless trainer is already running.

Start its independent Elo evaluator in another terminal:

```powershell
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-adaptive-010
```

Stop at a saved boundary:

```powershell
Set-Content runs/irelia-adaptive-010/STOP stop
Set-Content runs/irelia-adaptive-010/elo/STOP stop
```

Resume with the same launchers. Keep the external drive connected. Dashboard: [local training](http://127.0.0.1:5175/#training).

To start the server manually after stopping an existing server on that port:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-adaptive-010 --port 5175
```

## Why so many updates were rejected

In the first 100 iterations of run 009, 62 updates were rejected. The optimizer always tried 128 steps at learning rate 0.001. The guard then kept everything or restored everything using mean value error on nine reserved games. It did not check policy error or intermediate weights.

Frozen replay experiments reproduced the recorded candidate NLLs within 0.00000006, using the actual parent checkpoint, optimizer moments and sampling RNG. They found both harmful large updates and disagreement between the small validation window and later unseen games. At iteration 910, the full update increased future-game NLL by 0.146; a selected 32-step update at learning rate 0.0001 reduced it by 0.017. At 886, the old small window rejected an update even though its future-game error improved. A rejection is not, by itself, proof that an update hurts playing strength.

Across eight preselected historical cases, the original gate kept four complete updates; the proposed selection kept a useful prefix in all eight. On 72 later audit games, mean NLL change was -0.00125 for the original gated behavior and -0.02562 for the proposed selection. Mean policy error also improved slightly. Future audit games never selected a prefix. These are small retrospective experiments, not proof of long-run Elo improvement; some individual cases were worse. Full data: `research/rejection-ablation.json` and `research/rejection-findings.json`.

Reproduce the experiment without modifying saved models:

```powershell
.\.venv-directml\Scripts\python.exe scripts/analyze_rejections.py
```

## What changes

- **Smaller updates:** learning rate 0.0001, down from 0.001; at most 64 attempted steps, down from 128.
- **Prefix selection:** check weights after 8, 16, 32 and 64 steps. The starting model competes with every candidate. Retain the eligible prefix with the lowest combined value NLL and policy cross entropy; restore its matching optimizer state. Sampling RNG advances for all attempted steps, including discarded ones.
- **Separate component limits:** value NLL can worsen by at most 0.02 and policy cross entropy by at most 0.01, relative to the starting model. Combined error must improve. A value-only improvement cannot mask a policy regression beyond its limit.
- **Larger validation bank:** 48 reserved whole games, equally weighted. At least 24 are required. The bank advances as fresh games arrive; its files and traces are hash-checked. Source trajectories are fully replayed before importing their reserved games.
- **No cross-branch leakage:** the original reservation boundary remains iteration 872. Reserved games from run 009 stay excluded from gradients after migration. The same exclusion applies to both policy and value training. Exact stored outcomes remain unchanged; 10% value smoothing remains inside the loss only.

The original rules, search budget, temperature, replay window and champion promotion rule remain unchanged. Self-play and browser play retain champion 358 until a challenger qualifies through fresh paired games. New learner checkpoints are evaluated against that champion and the frozen source learner control; the random-action anchor remains. This branch has a separate Elo pool.

The bank is reused for model selection, not an independent final strength test. Fresh Elo games remain the strength check. Keeping more updates is useful only if subsequent measurements improve.

## Reading the dashboard

**16 / 64 updates retained** means the first 16 optimizer steps were kept and the rest discarded. **0 / 64** means the starting model won this iteration's comparison. An iteration still collects new self-play data even when it retains no parameter change. The dashboard shows both held-out value NLL and policy cross entropy.

`migration.json` records the preserved state, learning-rate change, original reservation boundary and validation-bank audit. `adaptive-ready.json` appears only after the complete staged migration is published. The learner's numbering continues from the source run; the simulator's champion can have an older iteration number.

```powershell
.\.venv-directml\Scripts\python.exe scripts/verify_training.py --run runs/irelia-adaptive-010
.\.venv-directml\Scripts\python.exe -m unittest discover -s tests -p test_adaptive.py -v
```

To resume the preserved old setup explicitly, first stop the new trainer, then use `.\.venv-directml\Scripts\python.exe scripts/train_stable.py --run runs/irelia-stable-009`. Do not run both trainers against the GPU unintentionally.

Reducing the learning rate when validation stops improving is also an established optimizer control; see [PyTorch's scheduler documentation](https://docs.pytorch.org/docs/2.15/generated/torch.optim.lr_scheduler.ReduceLROnPlateau.html). This implementation uses a recorded fixed reduction and prefix selection, rather than that scheduler.
