# Irelia mirror self-play

The CPU reference backend uses Gregg's actual pinned `zero.mcts` and `zero.net.Net`. Both seats search and play the original supplied Irelia main deck; completed games provide policy/value training targets. No API key, ChatGPT session or cloud service is used by the training process.

## Current rules and historical runs

The December 5 [FAQ-first re-audit](rules-audit.md) upgraded the engine to `irelia-reference-0.5`, retaining feature revision 4. It adds actual public-play payment checks and independent resource receipts to full-game sweeps, alongside the existing interaction, combat, privacy and farm tests. It fixes skipped permanent/Equip payment and stale priority passes after immediately resolving Hidden units. These are finite tests, not proof of every game history or independent judge certification.

Runs `irelia-cpu-001` through `003`, `irelia-faq-004` and `irelia-farm-005` use superseded rules. Farm 005 stopped at checkpoint 418. Their weights and data are retained, but the corrected engine rejects them. Their historical evaluations do not establish strength on the corrected rules. Farm 006 starts with random weights, a fresh optimizer and empty replay; no `--init-from` is used.

## Train without ChatGPT

For four local parallel workers and optional remote PCs, see [the farm runner](local-farm.md): `python scripts/train_farm.py --workers 4`. It defaults to `runs/irelia-farm-006`. The commands below describe the serial reference runner, which uses a separate directory.

From Command Prompt or PowerShell:

```powershell
cd C:\Users\Khang\Documents\ChatGPT\riftlab
python scripts/train_headless.py
```

On Windows, `.	rain.cmd` starts the same runner. Keep the terminal open. Training continues until Ctrl+C, process exit, shutdown or an error; there is no wall-clock cutoff or LLM monitoring. It uses local CPU, storage and electricity. Prevent Windows sleep if you want it to continue unattended.

The serial default destination is `runs/irelia-cpu-006`. The first invocation starts fresh. Later invocations resume compatible committed checkpoints, optimizer/RNG states and replay history. Ctrl+C preserves committed checkpoints; unfinished iteration work is not a saved checkpoint and may be repeated. The runner prints a short stop message. A Python `KeyboardInterrupt` traceback from the older launcher likewise usually means the process received an interrupt, such as Ctrl+C.

For a finite **total** of 20 iterations:

```powershell
python scripts/train_headless.py --iterations 20
```

For a separate fresh experiment:

```powershell
python scripts/train_headless.py --run runs/irelia-experiment
```

Do not reuse the historical PowerShell loop reading `irelia-cpu-003/summary.json`. The old continuation helper now refuses that superseded run. The new runner handles repeated iterations itself and locks its run directory against another instance of the same launcher.

A new default run uses 16 self-play games per iteration, 16 MCTS simulations per decision, a width-64 two-block residual MLP, 128 optimizer updates per iteration and one PyTorch thread. Each iteration evaluates eight games against uniform legal actions and four against the previous network. Settings are saved in `config.json`; resuming preserves them. The 1,600-decision safety cap remains: a capped game supplies no terminal training targets. No wall-clock cutoff does not mean unlimited game length.

## See whether it is working

The terminal prints real self-play game completions and optimization/evaluation progress. After an entire iteration commits, `summary.json` advances `latest_iteration` and a new checkpoint appears. A long game or evaluation can leave the checkpoint count unchanged while computation continues.

Start the local dashboard in a second terminal:

```powershell
cd C:\Users\Khang\Documents\ChatGPT\riftlab
npm start
```

Open [training records](http://127.0.0.1:5174/#training) or [AI play](http://127.0.0.1:5174/#ai). The server defaults to farm 006 and waits for its first compatible checkpoint. To play a serial run instead, pass `--run runs/irelia-cpu-006` to `python -m riftbound_zero.server`. The dashboard refreshes recorded artifacts; it does not run ChatGPT or launch training. Historical runs stay visibly superseded.

Read the latest saved iteration without the browser:

```powershell
Get-Content runs/irelia-farm-006/summary.json -Raw | ConvertFrom-Json | Select-Object status, latest_iteration
```

This PowerShell command is available after the runner creates the summary. In Command Prompt, use `type runs/irelia-farm-006/summary.json`. Substitute `irelia-cpu-006` when inspecting the serial run.

## Saved artifacts and resume

- `models/iter_*.pt`: committed weights, optimizer state, RNG states, architecture and provenance.
- `data/iter_*.npz`: compressed, non-pickle observations, legal masks, search visit policies and real terminal outcomes.
- `records/iter_*.jsonl`: seeded episode/action traces, including caps and failures.
- `eval/iter_*-random.json` and `eval/iter_*-previous.json`: paired-seat held-out evaluation.
- `config.json`, `metrics.jsonl`, `summary.json`, `report.md`: saved settings and measured results.
- `verification.json`: checkpoint and replay verification, when explicitly run.

Checkpoints require matching engine, rules/card inputs, feature layout, zero-core revision, training code and algorithm settings. Source or data changes require a new run. Historical incompatible weights and shards are never silently inherited.

The lower-level helper can continue a compatible existing run to a desired total:

```powershell
python scripts/continue_training.py --run runs/irelia-cpu-006 --iterations 20
```

It also has no wall-clock cutoff by default; an explicit `--time-limit` supplies one. Always pass `--run` to this older helper: its historical default remains the rejected run003 so old shell loops fail safely.

## Reproduce the installation and audit

On a fresh checkout, install Python 3.10+, NumPy and CPU PyTorch, then fetch the unmodified MIT zero-core revision:

```powershell
python -m pip install -r requirements-training.txt
python scripts/bootstrap_zero.py
```

The pin is `9538e15d1b1239e5ea49570b23e39713dcbd4363`. This backend uses Python reference PUCT, with no native Rust build. Throughput depends on hardware, game length and search budget.

Run the regular suites:

```powershell
python -m unittest discover -s tests -p test_*.py
npm test
```

Reproduce source-linked conformance and coverage:

```powershell
python -m pip install --no-cache-dir --target .tools/audit-deps coverage==7.16.2
python scripts/audit_conformance.py
python scripts/audit_regressions.py
python scripts/validate_engine.py --games 1000 --seed-start 50000 --audit-payments --max-decisions 6000 --output research/audit/engine-validation-v05.json
python scripts/validate_engine.py --games 1000 --seed-start 60000 --audit-payments --sideboard --max-decisions 6000 --output research/audit/sideboard-validation-v05.json
python scripts/render_rules_audit.py
```

Verify a compatible run after it has saved checkpoints:

```powershell
python scripts/verify_training.py --run runs/irelia-farm-006
python scripts/report_training.py --run runs/irelia-farm-006
```

The verification report states how many checkpoints, games and positions were checked. Do not interpret an older verification file as coverage of later checkpoints.

## What the loop learns and what it does not

For each seeded game, zero-core PUCT samples hidden worlds consistent with represented player knowledge, queries masked network policy/value estimates, and records search visit targets. After a real terminal result, it attaches seat-relative outcome targets. AdamW updates the network against policy and outcome cross-entropy, with finite-gradient checks and a replay window. Evaluation uses separate paired-seat seeds; only completed pairs contribute scores.

Latest is not automatically strongest. The same held-out seed set is reused across iterations, and the small startup evaluations do not establish competitive strength. There is no fabricated Elo or equilibrium guarantee.

This is best-of-one using 39 shuffled cards plus Fervent, Blade Dancer, six runes of each domain and one battlefield selected from each seat's supplied three. The Good Stuff retains its printed Chaos identity. All sideboard identities have focused rules fixtures, but training does not learn swaps, best-of-three or used-battlefield elimination. The manual tabletop and sideboard planner remain separate tools.

Hidden-world sampling is approximate. It preserves currently represented hard knowledge, Hidden eligibility, known bottom groups and public rune order. Ambiguous hidden-capable hand knowledge can be conservatively forgotten after secret choices. It is not a complete perfect-recall belief engine. Native batched search, stronger belief methods, broader human/judge review and larger evaluations remain future work.
