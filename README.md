# Rift Lab

A local Riftbound Irelia mirror workbench with an experimental rules engine, real self-play training, and a browser opponent using Gregg's [zero-core](https://github.com/greggg230/zero-core) MCTS and policy/value network. Inspired by [Delver Lab](https://delverlab.greggg230.com/) and [Stew](https://stew.greggg230.com/).

## Mode A research

Start with the [paper field study](mode_a/README.md), the [native simulator](mode_a/sim/README.md), and [effect tests and limitations](mode_a/sim/PRIMITIVES.md). The [coverage plan](mode_a/sim/POOL.md) ranks development priorities. The Rust simulator supports [Irelia and Vex](mode_a/sim/IRELIA_VEX.md) from the saved tournament lists. Production run directories and model weights stay local.

## Run

Current GPU run: [self-play with10% root noise](docs/noise-training.md). `.\train-gpu.cmd` resumes `irelia-noise-016` continuously; `.\track-gpu-elo.cmd` runs its rater. It continues run015's learner751 with weights, optimizer/RNG state, training history and Elo evidence preserved. Only exploratory root noise changes from25% to10%; hard-outcome value training/selection, move temperature, search budgets and evaluation behavior remain unchanged. Each iteration evaluates2 random games and8 against the previous network; Elo favors prior checkpoints with16 random games and160 per network opponent. Forced-action and rune-copy optimizations remain active. The [current dashboard](http://127.0.0.1:5175/#training) distinguishes the learner from the retained playing champion.

Checkpoint ratings: [Elo tracking guide](docs/elo.md). Run `.\track-elo.cmd` alongside training to maintain the local ladder and `models/best.pt`.

Optional AMD/NVIDIA acceleration: [GPU training guide](docs/gpu-training.md), with shared batched inference, state-preserving continuation and measured CPU/GPU benchmarks.

The AI workspace requires Python 3.10+ with NumPy and CPU PyTorch. These are installed on the current machine. The audited zero-core checkout is already present. On a fresh checkout:

```sh
python -m pip install -r requirements-training.txt
python scripts/bootstrap_zero.py
```

Start the complete workspace:

```sh
npm start
```

Open http://127.0.0.1:5174/#ai to play or http://127.0.0.1:5174/#training to inspect saved runs. No API key, cloud account, GPU or Rust compiler is required for this reference backend.

`npm run test:engine` runs the Python rules, privacy, search, checkpoint and API checks. `npm test` runs the original JavaScript study-tool checks. `npm run build` produces the static study UI in `dist/`; AI and run-artifact routes require the Python server.

The study tools alone still work with Node.js 20+ and no package install: `npm run study` serves them on port 5173. To serve the static build in PowerShell:

```powershell
$env:SERVE_DIST = '1'
npm run study
```

## Included

- Deterministic game state, explicit legal decisions, costs, resource pools, response chains, combat, scoring, listed card effects and seat-safe hidden-information sampling.
- Real zero-core Python reference PUCT search and its residual policy/value network; completed-game policy/value training targets, guarded atomic checkpoints, resume and paired-seat evaluation.
- Browser play against the saved checkpoint, position analysis and an artifact-backed training dashboard.
- The exact supplied list: 39 shuffled cards plus Irelia, Fervent; Blade Dancer legend; three battlefield choices; six Calm and six Chaos runes; ten-card sideboard.
- Thirty card identities with text, images and provenance from the official Riot gallery.
- Reproducible opening hands and the official up-to-two-card set-aside/redraw/bottom-deck mulligan.
- Balanced sideboard swaps, filtering, plan persistence and deck-list export.
- Exact hypergeometric draw odds and hit distributions for individual cards or a selected pool.
- A manual two-seat tabletop with two active battlefields, hidden opposing hand, card zones, exhaustion, Might adjustments, legend exhaustion, rune and point counters, undo, notes and manual results.
- Browser-local sessions, action replay, and versioned JSON import/export. Exports include both hidden hands and deck order for study, so share after a game.

## Training and scope

The December 5 re-audit produced engine `irelia-reference-0.5`. It corrects skipped permanent/Equip payments and consecutive-pass handling after immediately resolving Hidden units. See the [source-linked rules audit](docs/rules-audit.md) for measured conformance, independent payment receipts, fresh main-deck and sideboard stress games, all 30 card identities, and remaining gaps. Finite tests do not prove every possible interaction.

This is **an experimental self-play backend**, with no solved-mirror or tournament-certification claim. The bot uses the original main deck in a single game. It does not learn sideboarding, play best-of-three, or eliminate previously used battlefields. The original manual tabletop remains a separate tool and does not adjudicate card rules. Its sideboard plans do not modify the trained matchup.

Runs `irelia-cpu-001` through `003`, `irelia-faq-004` and `irelia-farm-005` are superseded. Farm 005 stopped at checkpoint 418. Their weights and data remain preserved, and the corrected engine rejects them. Run 006 starts with random weights, a fresh optimizer and empty replay. Historical strength measurements do not establish strength under the corrected rules.

Start fresh self-play, then automatically continue it without a time cutoff or ChatGPT monitoring:

```sh
python scripts/train_farm.py --workers 4
```

The default farm run is `runs/irelia-farm-006`. Ctrl+C stops it; the same command resumes compatible saved checkpoints. Add `--iterations 20` for a finite total. No capped or failed episode is relabeled as a draw or given a terminal training target. See [training and reproduction](docs/training.md) and [architecture](docs/solver-architecture.md).

For the serial reference runner:

```powershell
python scripts/train_headless.py
```

The serial runner defaults to its separate `runs/irelia-cpu-006` directory. The [farm runner](docs/local-farm.md) replays every returned game, preserves seed ordering, and keeps optimization/checkpointing central. Do not initialize either corrected run from the old checkpoints.

The same runner can accept trusted remote PCs with `--remote-host 0.0.0.0 --remote-port 5176`. Build their source ZIP with `python scripts/package_farm_worker.py`; the [farm guide](docs/local-farm.md#add-remote-pcs) covers setup, the private token file and matching dependencies. Remote mode is optional and disabled by default.

## Data and storage

Card text and images come from [Riot's card gallery](https://playriftbound.com/en-us/card-gallery/) (retrieved November 29, 2026), inspected printed images, and official errata. The Good Stuff uses its printed **Chaos** identity; the gallery's erroneous Body metadata was corrected. Equipment granted effects are included. Per the requested audit policy, [Riftbound FAQ](https://www.riftboundfaq.com/) reviewed rulings take priority, with [Riot's Rules Hub](https://playriftbound.com/en-us/rules-hub/), current text and errata supplying remaining rules. Sources were reviewed December 4, 2026. Exact inputs and sources are frozen in [verified-card-effects.json](research/verified-card-effects.json) and the [FAQ source index](research/audit/faq-source-index.json). Card images and Google fonts need a network connection; game/search/training computation is local.

Sessions and plans live in localStorage on the browser and origin in use. Up to 40 sessions are retained; export older sessions to keep them. Switching browser or hostname does not transfer this storage. There is no multiplayer service, user account or cloud sync.

The Python engine server binds only to `127.0.0.1`. AI games are in server memory; restarting it clears those games. Engine replay exports are available after a game ends. Training artifacts live under `runs/`, separate from browser-local manual sessions. The static build does not include model files or expose a remote training service. No hosted deployment was created because Sites is unavailable in this workspace.

Unofficial fan project. Riftbound card names, images and text are owned by Riot Games. This project is not endorsed by Riot Games.
