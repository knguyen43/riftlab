# Self-play with 10% root noise

Run016 is preserved as the stopped16-simulation source. The default GPU launchers now continue run020 with all finite updates applied, 256 steps and24 fresh diagnostic games. A separate latest-learner actor experiment is available; see [the current setup guide](search32-training.md).

The original 16-simulation run is `runs/irelia-noise-016`, stored at `D:\RiftLab\runs\irelia-noise-016` through the workspace's `runs` junction. Run015 stopped cleanly at learner checkpoint **751**, with all **2,912 Elo seed pairs** completed and saved. It remains available as the baseline.

Only the **exploratory self-play Dirichlet root-noise fraction changes from25% to10%**. Dirichlet alpha remains0.3; move temperature remains1 throughout the1,600-decision game budget. Self-play and evaluation retain16 search simulations. Value smoothing remains0, and training/selection retain hard-outcome value CE plus policy CE, the existing safety limits and exact model/Adam rollback. Evaluation and simulator search do not apply this self-play override.

The continuation preserves the latest learner's neural weights, Adam moments/counters, all RNG states, numbered checkpoint history, replay targets, validation reservations and retained playing champion. Existing replay keeps its original25%-noise targets; new self-play supplies10%-noise targets. The three-iteration replay window naturally replaces those inherited shards. Historical metrics remain unchanged.

The eight local workers, shared DirectML inference, batch size, learning rate, seed sequence, replay window, evaluation allocation and champion-promotion rule are unchanged. A versioned adapter installs the override in each spawned worker; new self-play records include `selfplay_root_noise_fraction: 0.1` for verification. The legacy search packages remain untouched.

From PowerShell in `C:\Users\Khang\Documents\ChatGPT\riftlab`, use separate terminals:

```powershell
.\train-gpu.cmd
.\track-gpu-elo.cmd
```

These commands resume run016 continuously without a wall-clock cutoff or ChatGPT monitoring. A running trainer holds its lock; do not start a second copy. Keep the external drive connected.

Graceful stops:

```powershell
Set-Content runs/irelia-noise-016/STOP stop
Set-Content runs/irelia-noise-016/elo/STOP stop
```

The trainer finishes its current iteration before stopping. The Elo stop signal stops its independent evaluator; let a pending batch finish before sending it if you want the full batch recorded first.

Open [the training dashboard](http://127.0.0.1:5175/#training). Its server command is:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-noise-016 --port 5175
```

Evaluation still uses2 random games and8 preceding-network games per iteration. Independent Elo uses8 random pairs and80 pairs per neural opponent, with neural games first. Completed Elo evidence carries forward because all transferred model weights and evaluation behavior are identical. The new metadata has a separate pool identifier; original pools remain archived. Future checkpoints need fresh evidence for promotion.

`migration.json` and `research/noise-continuation-transfer.json` record the source hashes, validation and Elo transfer. The initialization retains the historical optimizer accounting offset and records the actual inherited Adam count separately. This is a controlled exploration trial; steadier targets do not guarantee stronger play.
