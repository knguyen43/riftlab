# Hard-outcome value training

Run `runs/irelia-value-015`, stored at `D:\RiftLab\runs\irelia-value-015`, stopped at checkpoint **751** with its Elo batch complete. The active continuation is [self-play with10% root noise in run016](noise-training.md). Run015 continued run014's checkpoint507 with the value-objective change described below. Both source runs remain available as baselines.

Only **value smoothing changes from 0.1 to 0**. The existing trainer supports this configuration: value training uses exact terminal outcomes, and prefix selection scores hard-outcome value cross entropy plus policy cross entropy. The selector retains its equal-game weighting, candidate prefixes, component safety guards and matching model/Adam rollback.

The learner's weights, Adam moments/counters, all RNG states, numbered checkpoint history, replay arrays and validation reservations are preserved. The playing champion transfers separately. Stored outcomes were already exact; replay targets do not change. Older metric rows retain their original smoothing and selection scores. Checkpoint/replay metadata is resealed for the new configuration, with source hashes recorded in `migration.json`.

Exploration is unchanged: root Dirichlet alpha **0.3**, noise fraction **0.25**, temperature **1** through all 1,600 allowed decisions, and **16** search simulations. The eight local game workers, shared DirectML inference, learning rate, replay window and evaluation allocation remain unchanged. Forced-action and equivalent-rune optimizations remain active.

From PowerShell in `C:\Users\Khang\Documents\ChatGPT\riftlab`, use separate terminals:

```powershell
.\train-gpu.cmd
.\track-gpu-elo.cmd
```

These commands resume run015 continuously without a wall-clock cutoff or ChatGPT monitoring. A running trainer holds its lock. Keep the external drive connected.

Graceful stops:

```powershell
Set-Content runs/irelia-value-015/STOP stop
Set-Content runs/irelia-value-015/elo/STOP stop
```

The trainer finishes its current iteration before stopping. The Elo stop signal stops its separate evaluator; do not send it during a batch if you want that entire batch to finish first.

Open [the training dashboard](http://127.0.0.1:5175/#training). To start its server:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-value-015 --port 5175
```

Evaluation still uses **2 random games and 8 games against the preceding network per iteration**. Independent Elo uses **8 random pairs and 80 pairs per neural opponent**, with neural opponents first. The source's completed match files and scores carry forward because model weights, inference and search are identical at transfer. The changed training configuration has a new pool identifier; the original pool remains archived. Champion promotion still requires fresh paired head-to-head evidence under the existing rule.

The initialization keeps the historical optimizer accounting offset; `inherited_optimizer_steps` records the actual Adam step count at transfer. This avoids counting copied history twice. `migration.json` and `research/value-objective-transfer.json` document the continuation. Compare new checkpoints against the transferred learner and retained champion; lower loss alone does not establish stronger play.
