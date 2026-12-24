# Faster self-play without changing the rules engine

This preserved branch, `runs/irelia-fastplay-013`, stopped at490. The active launchers now target [evaluation-focused run014](matchplay-training.md). Its artifacts remain at `D:\RiftLab\runs\irelia-fastplay-013`. It continues from run 012's saved learner checkpoint **478**. Neural weights, Adam state, Python/NumPy/PyTorch RNG states and the three recent replay shards are transferred with replay verification. The retained playing champion, initially **359**, is transferred separately. Run 012 stopped cleanly at 478 and remains preserved.

## Start, stop and view

From PowerShell in `C:\Users\Khang\Documents\ChatGPT\riftlab`:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_fastplay.py --run runs/irelia-fastplay-013
```

This resumes continuous DirectML training with eight local game workers, independently of ChatGPT and without a time cutoff. A running trainer holds a lock, so another launch cannot start a duplicate. The independent rating process uses two CPU workers:

```powershell
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-fastplay-013
```

Open [the training dashboard](http://127.0.0.1:5175/#training). Graceful stops preserve saved checkpoints and completed work:

```powershell
Set-Content runs/irelia-fastplay-013/STOP stop
Set-Content runs/irelia-fastplay-013/elo/STOP stop
```

Rerun the corresponding launcher to resume. Keep the external drive connected. The explicit training command is:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_fastplay.py --run runs/irelia-fastplay-013 --workers 8
```

To start the local server after stopping another server on that port:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-fastplay-013 --port 5175
```

## What gets skipped

When only one effective action exists, self-play takes it without MCTS or neural inference. This includes pass-only priority windows and payments whose remaining options are interchangeable rune copies. Every actual action, revelation key and training row stays in the replay. Its value label still comes from the completed game. Analysis requests that require a position value make one neural evaluation without tree search.

Passing alongside floating resources is still a choice. Skip, Finish and optional stopping remain available. Ordinary branching roots without duplicate rune choices use the original canonical search adapter. Branching roots retain their configured 16-simulation budget.

## Equivalent rune choices

Search groups copies only when operation, owner, domain and the rune's entire state match. Previously selected rune objects are protected by scanning for references in pending effects, the chain, events, decision context and other game state. Different colors, ready/exhausted recycling, tapping versus recycling, resource-pool allocations and mixed-color recycle order stay distinct. Unknown state disables grouping conservatively.

The engine's full legal menu and observation remain unchanged. Search adds the original priors within each equivalence class and searches its representative. The resulting class policy is spread uniformly over its physical copies for training; actual play uses a representative. This avoids spending search on interchangeable copies without dropping legal actions from training masks.

Rune slots are still visible to the existing neural architecture, so this is a separately versioned decision protocol. Rules-equivalent choices need not have produced identical predictions under the older model. The separate Elo pool will measure playing strength.

## Preserved learning state and evidence

The selection fix, learning rate, architecture, retained-champion actor, exploration schedule and game rules retain their run 012 settings. Original validation reservation origin **359** is preserved, so transferred holdout games cannot leak into training. Transferred historical replay keeps its original policy targets; newly generated episodes use the class policy described above. Source and target fingerprints and hashes are recorded in `migration.json`.

Records include per-episode `fastplay` counters. Iteration metrics aggregate these under `selfplay.pool.fastplay`, including forced roots, aliases removed, requested/performed simulations and neural evaluations. These counters describe the returned episodes; inference-service counters separately describe work actually performed in that collection, including cache effects.

A controlled CPU benchmark on 60 frozen recorded positions measured **4.35s to 3.15s**, approximately **1.38x** faster, with neural calls falling from **960 to 624**. Ordinary roots without aliases were at parity. Rune-class bookkeeping added overhead on some branching resource positions; forced-root savings produced the net gain. The sample deliberately contained 20 forced positions, so it is not a whole-farm speed guarantee or a strength result. See `research/fastplay-benchmark.json`.

```powershell
.\.venv-directml\Scripts\python.exe -m unittest discover -s tests -p test_fastplay.py -v
.\.venv-directml\Scripts\python.exe -m unittest discover -s tests -p test_rune_choices.py -v
.\.venv-directml\Scripts\python.exe scripts/verify_training.py --run runs/irelia-fastplay-013
```

Release verification passed **268 Python tests**, **53 JavaScript tests** and the frontend build. The first GPU iteration, checkpoint **479**, completed 16 games and replay-verified all **4,293 positions**, plus 12 evaluation games. It bypassed search on **1,278 forced roots**, avoiding **20,448 requested simulations**. Every new policy target retained the full legal menu and shared class probability uniformly over aliases. The optimizer retained 32 new updates on top of 3,382 inherited steps. Transfer verification also matched all neural parameters, Adam/RNG states and 11,447 historical replay positions exactly. Receipts: `research/fastplay-release-validation.json` and `research/fastplay-transfer-check.json`.
