# Radiance generalist pilot

The pilot trains one shared actor and value network from scratch on the 29 frozen game-one lists. The schedule shuffles all 841 ordered matchups with each starting seat, including mirrors, before repeating. It uses fresh game seeds for each block. It does not optimize lists or sideboarding. Field weights are reserved for later deck comparisons.

The default architecture remains V1. The [V2 study](V2.md) covers compact observations, shared card features and legend adapters, including how to migrate a copy of a V1 checkpoint into a separate run.

## Continuous training

Use `--continuous` instead of `--games` to keep training until a STOP request. The local continuation `radiance-ppo-002` started from a copy of the completed pilot's `latest.pt` at 100,000 games, using the original simulator binary. It retains the optimizer, random generators, evaluation opponent and shuffled schedule position. The original pilot directory remains separate. Only the game limit may change when switching a checkpoint to continuous mode. The progress target is null.

To check or pause the continuation in PowerShell, set the run directory and inspect the latest status.

```powershell
$run = 'D:\RiftLab\runs\radiance-ppo-002'
Get-Content "$run\progress.json","$run\fuzz.json"
```

To pause, run `New-Item -ItemType File -Path "$run\STOP"` and wait for the paused phase. After the trainer exits, resume from the repository root with the same simulator build.

```powershell
if (Test-Path "$run\STOP") { Remove-Item -LiteralPath "$run\STOP" }
python -B -u -m mode_a.ppo --run $run --continuous --interval 10000 --batch 48 --threads 4 --fuzz
```

## Check the original pilot

In PowerShell on the training PC, use the following commands. The background processes continue while the PC stays awake and the external drive is connected. No chat session is needed.

```powershell
$run = 'D:\RiftLab\runs\radiance-ppo-001'
Get-Content "$run\progress.json" -Raw | ConvertFrom-Json
Get-Content "$run\fuzz.json" -Raw | ConvertFrom-Json
Get-Content "$run\fuzz.log" -Tail 2
Get-ChildItem $run -Filter 'eval-*.json'
Get-Content "$run\stderr.log" -Tail 10
```

The games counter advances when a batch is saved. Check that it increases over time. The phase changes while evaluation runs. The evaluated counter records the most recent finished milestone. Read training.jsonl for historical updates. The last status can be stale after a crash. Check the reported process ID with Get-Process and review stderr.log if the counter stops.

## Pause and resume

To pause after the current batch and any evaluation due at that boundary, create a stop file.

```powershell
New-Item -ItemType File -Path "$run\STOP"
```

After progress.json says paused, resume from the repository root. Keep the same build and settings. The run directory is locked against a second trainer.

```powershell
$run = 'D:\RiftLab\runs\radiance-ppo-001'
if (Test-Path "$run\STOP") { Remove-Item -LiteralPath "$run\STOP" }
python -B -u -m mode_a.ppo --run $run --games 100000 --interval 10000 --batch 48 --threads 4 --fuzz
```

This foreground command needs its terminal open. A fresh directory starts a new experiment. The latest.pt file contains model, optimizer, previous opponent, counters and both random generators. Only load trusted local checkpoints. Each milestone also produces model-N.pt for inference. The trainer checks the simulator binary digest on resume. Rebuilding or changing training code mid-experiment can invalidate comparability.

## Protocol

- [Adapter and network](generalist.py) use the acting player's masked 16,384 features plus visible card IDs and two public legend IDs. A shared embedding layer represents cards. Per-card state, pooled by seat, joins the global state. Action scoring uses legal choices with shared physical card parameters. The model has no recurrence or explicit belief head.
- [PPO](ppo.py) plays both seats with a fixed policy for each batch. It skips singleton decisions, merges interchangeable runes and scores complete games with +1 or -1. Each seat has a separate timeline for generalized advantage estimation, with gamma 1 and lambda 0.98. Two shuffled epochs use minibatches of up to 512 decisions, Adam at 0.00025, policy clipping 0.2, value coefficient 0.5, entropy coefficient 0.01 and gradient norm limit 0.5.
- At each 10,000 training games, stochastic evaluation compares the candidate against uniform random legal choices and the previous 10,000-game checkpoint. The first previous opponent is the untrained network. Each opponent plays 116 paired deals, 232 games. Each deal keeps the opening seat and lists fixed while the agents swap seats. Results include paired scores of 0, 1 or 2 wins. These games never enter optimizer batches. The fixed panel samples four opponent offsets per registration. It is a monitoring signal. Use new seeds and broader matchups before making a strength claim.
- One separate native fuzzer repeats 1,682-game campaigns with fresh seeds, 12 forks and depth 96. A fuzz failure preserves traces under failures and stops that worker. The independent learner continues. Check fuzz-history.jsonl and fuzz.json before trusting subsequent checkpoints. A training transition fault saves fault-*.trace and interrupts the trainer before an invalid batch can be learned. See the [replay guide](sim/FUZZING.md).

## Build and check a fresh installation

Use a release build, Python with NumPy and PyTorch, and Cargo on PATH. Run from the repository root before starting a trainer. Windows locks the loaded DLL.

```powershell
cargo build --release --offline --locked --manifest-path mode_a/sim/Cargo.toml --lib --bin rules-fuzz
python -B -m unittest mode_a.sim.test_ppo
```
