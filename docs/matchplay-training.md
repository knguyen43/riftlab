# Evaluation focused on prior networks

Run `runs/irelia-matchplay-014`, on the external drive at `D:\RiftLab\runs\irelia-matchplay-014`, stopped at checkpoint **507** after its Elo batch finished. The active continuation is [hard-outcome value training in run015](value-training.md). Run014 continued saved learner **490** from run013, preserving numbered checkpoints, optimizer/RNG state, training history, replay, validation reservations and completed Elo evidence. Run013 remains available and stopped at490.

| Evaluation | Previous allocation | Current allocation |
| --- | ---: | ---: |
| Per iteration versus random | 8 games | 2 games |
| Per iteration versus preceding network | 4 games | 8 games |
| Elo versus random | 64 pairs /128 games | 8 pairs /16 games |
| Elo per prior checkpoint | 64 pairs /128 games | 80 pairs /160 games |

Elo queues prior-network opponents first and interleaves them. Each seed pair still swaps seats. Previously completed random games remain in the ledger; only unplayed jobs were rebalanced. The pending batch preserved167 recorded pairs and now has57 remaining network pairs and zero remaining random pairs. Future batches use the new8/80 allocation.

From PowerShell in `C:\Users\Khang\Documents\ChatGPT\riftlab`:

```powershell
.\train-gpu.cmd
.\track-gpu-elo.cmd
```

Use separate terminals for these commands. They resume the trainer and rater, run independently of ChatGPT, and have no wall-clock cutoff. A running process holds its lock. The trainer uses eight local game workers with shared DirectML inference; the rater uses two CPU workers. Keep the external drive connected.

Graceful stops:

```powershell
Set-Content runs/irelia-matchplay-014/STOP stop
Set-Content runs/irelia-matchplay-014/elo/STOP stop
```

Open [the dashboard](http://127.0.0.1:5175/#training). The server command is:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-matchplay-014 --port 5175
```

The source training metrics remain in the history, with their actual original8/4 evaluation counts. The new2/8 diagnostic allocation applies after checkpoint490. `initialization.optimizer_steps` remains the accounting offset for that copied history; `inherited_optimizer_steps` records the3710 optimizer updates present at transfer. No updates are counted twice.

The per-game Elo protocol is unchanged, so its existing pool and ratings can continue after rebasing checkpoint paths. `migration.json` records the allocation and queue change. Numbered checkpoint and match files remain byte-identical. The [fast self-play guide](fastplay-training.md) explains forced-action and rune-copy handling.
