> Current GPU branch: [evaluation focused on prior networks](matchplay-training.md). `track-gpu-elo.cmd` targets `irelia-matchplay-014`, scheduling8 random pairs and80 pairs per prior checkpoint, with network games first. Completed ratings and games are preserved because the per-game protocol is unchanged. The legacy CPU commands below still target run006.

# Checkpoint Elo and the strongest rated model

Open the local [training dashboard](http://127.0.0.1:5175/#training) to see the Elo curve, approximate uncertainty intervals, rankings and strongest rated checkpoint. It refreshes every five seconds. Missing checkpoints receive no invented rating.

The evaluator runs independently of training, without ChatGPT, an API key or a time limit. It never updates network weights, training samples, optimizer state or training configuration. Keep the external D: drive connected.

## Start or resume

Leave your trainer running. Open a **second PowerShell window**:

```powershell
cd C:\Users\Khang\Documents\ChatGPT\riftlab
.\track-elo.cmd
```

This watches `runs/irelia-farm-006`, using **two CPU processes, one PyTorch thread each**, at below-normal priority on Windows. It resumes an unfinished evaluation batch before starting another. Keep the terminal open; rerun after rebooting. No ChatGPT monitoring is needed.

| Default | Behavior |
| --- | --- |
| Cadence | Latest committed checkpoint once it is at least 16 iterations newer than the last completed candidate evaluation |
| Search | 16 MCTS simulations per neural decision, deterministic move selection |
| Opponents | Random legal actions, current strongest rated checkpoint, and checkpoints 16, 32 and 64 iterations behind the candidate; missing/self/duplicate opponents are skipped |
| Games | 16 fresh seed pairs per opponent: 32 games, candidate in both seats |
| Capacity | At most five opponents / 160 games per candidate with defaults |
| Backlog | Selects the newest committed candidate when free; intermediate checkpoints can be skipped |

Training may advance while a batch runs. Evaluations use frozen, hashed numbered checkpoints. Historical opponents also receive ratings when connected by matches to random play, so the graph includes some checkpoints tested only as opponents.

For a lighter CPU load:

```powershell
.\track-elo.cmd --workers 1 --every 32
```

For Gregg's full powers-of-two historical schedule:

```powershell
.\track-elo.cmd --offsets 1,2,4,8,16,32
```

Offsets are multiplied by `--every`. More opponents/pairs add evaluation work, without adding training data. A different `--simulations` value creates a separate rating pool because search effort changes the player being rated.

## Stop only Elo

Press **Ctrl+C in the Elo terminal**. Recorded pairs remain saved; unfinished pairs rerun with the same persisted seeds on restart. The trainer keeps running.

For a detached evaluator, from the project directory:

```powershell
Set-Content runs/irelia-farm-006/elo/STOP stop
```

The evaluator checks this flag while waiting or evaluating, stops its workers, and removes the flag. This is separate from the trainer's `runs/irelia-farm-006/STOP`. An operating-system lock prevents two trackers writing the same run.

## Interpret the ratings

This uses Gregg's actual pinned `zero.elo.add` and `zero.elo.fit`: a Bradley–Terry fit over all recorded head-to-head results with a weak Gaussian prior. Random legal play is fixed at **1000 Elo**. Older ratings are refitted as new results arrive, so historical values can change as evidence grows.

An Elo difference of about 191 points corresponds to a fitted 75% score expectation, not a guaranteed match result. Ratings apply only within this engine, deck and search pool. They are not human/tournament Elo.

The **strongest rated checkpoint** has the highest fitted Elo among models connected to the anchor with **at least 32 complete rated games**. Its lead can be uncertain. Intervals are approximate model-based 95% intervals from Gregg's fitter; same-seed games can be correlated. The leader is a point-estimate leader, not a statistically certified champion. Unanchored models and smaller samples cannot lead.

Only complete two-seat pairs contribute results. Failed, aborted and decision-capped pairs are retained and reported as excluded. No loss is silently replaced by a new seed. Existing 1600-decision and 200-turn safety caps remain; these are not elapsed-time limits.

Training's small, repeatedly reused random/prior evaluation seed sets are **not imported into Elo**. The initial ladder uses the separate 192-game fresh-seed checkpoint-336 evaluation, replay-validated on import. It covers checkpoints 168, 335 and 336. Reimporting identical pairs does not count them twice. New batches persist private fresh seed ranges before workers start.

## Saved files on D:

The workspace `runs` junction points to `D:\RiftLab\runs`:

| File under the run | Purpose |
| --- | --- |
| `elo/active.json` | Active engine/search pool |
| `elo/tracker.json` | Last saved status, PID and progress heartbeat; a force-killed process can leave a stale heartbeat |
| `elo/sims-16-<hash>/state.json` | Durable match ledger, model hashes, resumable batch pointer and leader history |
| `elo/sims-16-<hash>/results.json` | Gregg-compatible aggregated head-to-head scores |
| `elo/sims-16-<hash>/ratings.json` | Dashboard ratings, uncertainty, rankings, leader and counts |
| `elo/sims-16-<hash>/matches/` | Full per-pair replay records |
| `elo/sims-16-<hash>/batches/` | Frozen jobs and seeds for recovery |
| `elo/sims-16-<hash>/best.pt` | Copy of the strongest rated eligible model in that pool |
| `models/best.pt` | Atomic copy of the active pool's leader; absent until a model qualifies |
| `models/index.json` | Leader's original numbered checkpoint, SHA-256, Elo and rankings |

Numbered checkpoints are preserved. `models/best.pt` is an inference checkpoint copy, **not a replacement training-resume checkpoint**: training continues from its committed summary and corresponding optimizer/replay state. Browser play continues using the latest committed model; `models/index.json` identifies the strongest rated model.

Rules, deck, runtime, search budget and evaluation implementation identity isolate incompatible pools. Current-engine loading rejects old engine-0.4 checkpoints. Rating scripts, dashboard and server changes do not alter the training fingerprint.

## Manual evaluation

One candidate batch, then exit:

```powershell
python scripts/track_elo.py --once
```

A specific candidate and opponent (random is always included):

```powershell
python scripts/track_elo.py --once --iteration 336 --opponents 335 --pairs 16
```

Import/refit without playing new games:

```powershell
python scripts/track_elo.py --import-only --import-evaluation D:\RiftLab\runs\irelia-farm-006\evaluations\strength-0336-fresh-20261206
```

Stop the existing tracker before manual commands that write this run. Import requires matching search settings and current-engine checkpoint hashes, plus either the current evaluator source or a hash-verified archived source with unchanged game-play functions. All completed imported traces are replayed; incomplete pairs are excluded. Raw per-iteration training win rates are insufficient evidence for import.

Accelerated execution branches use their matching Python environment and a separate pool; `.\track-gpu-elo.cmd` now targets `runs/irelia-matchplay-014`. See [GPU training](gpu-training.md). Historical CPU, GPU, canonical representation and selection experiment pools are retained independently.
