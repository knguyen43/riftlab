# RiftLab

RiftLab is a local research project for **Riftbound deck selection and self-play**. The goal is to find which decks and card choices hold up against a projected tournament field as the AI gets better at piloting them.

The current experiment covers **29 Radiance tournament lists, 28 legends and 347 distinct card identities**. A shared policy has completed 100,000 games of self-play. Deck optimization, learned sideboarding and a validated tournament ranking are still open research questions.

| I want to… | Start here |
|---|---|
| Explore the North American paper metagame | [Field study](mode_a/README.md) · [Tournament lists](mode_a/starting_lists.json) · [Matchup data](mode_a/matchups.csv) |
| Run a game or inspect the rules | [Rust simulator](mode_a/sim/README.md) · [Effect engine](mode_a/sim/EFFECTS.md) · [Deck coverage](mode_a/sim/CROSS_POOL.md) |
| Check a ruling or reproduce a failure | [Rules matrix](mode_a/sim/RULES_MATRIX.md) · [Fuzzing and replay](mode_a/sim/FUZZING.md) |
| Train the 29-deck generalist | [PPO guide](mode_a/PPO.md) · [Network](mode_a/generalist.py) · [Trainer](mode_a/ppo.py) |
| Compare V1 and V2 | [Results and method](mode_a/V2.md) · [Six variants](mode_a/v2.py) · [Benchmark](mode_a/bench_v2.py) |
| Practice the Irelia mirror | [Browser setup](#irelia-mirror-and-browser-tools) · [Irelia rules audit](docs/rules-audit.md) |

## Radiance research

The [field study](mode_a/README.md) uses tournament results to estimate what players might face. Its matchup records describe human results by legend. The simulator lets us test specific lists under controlled conditions.

The [Rust engine](mode_a/sim/src) handles card effects, targeting, costs, priority, combat, replacement effects and ordered triggers. Its Python adapter exposes the acting player's observations and legal actions to a shared PyTorch policy and value network. Training uses proximal policy optimization (PPO) on complete games. Forced moves advance without a policy decision.

A training block covers all 841 ordered deck pairings, including mirrors, with each player starting once. This gives 1,682 games per block. Every list receives equal exposure during training. The projected field weights are reserved for later deck comparisons.

### Completed pilot

The [multi-checkpoint deck evaluation](mode_a/results/pilot-001/README.md) compares all 29 lists at ten stages of training. It includes a sortable heatmap, North American and equal-opponent rankings, and a separate 10k versus 100k pilot comparison.

The local run `radiance-ppo-001` completed **100,000 games of self-play** using the registered starting lists without sideboarding. It recorded 23,459,442 policy decisions and 6,013,555 forced moves. The trainer evaluated every 10,000 games. The table shows the final checkpoint's results.

| Opponent | Wins | Losses | Win rate |
|---|---:|---:|---:|
| Uniform random legal actions | 229 | 3 | 98.7% |
| 90,000-game checkpoint | 131 | 101 | 56.5% |

Each comparison used 116 paired deals. The agents swapped seats while the lists and starting player stayed fixed. Evaluation games were excluded from training. The fixed panel samples four opponent offsets per registration, so these results measure progress on a limited panel. They do not establish the strongest deck or performance against human players.

The pilot used a fixed simulator build. Later rules fixes, including battlefield token history and Vex cost ordering, are in the repository. A fresh run on the current code uses those fixes. Model weights, checkpoints and raw run logs stay local.

### Run locally

The following commands use Windows PowerShell from the repository root. Install a current stable Rust toolchain with Cargo and Python 3.11 or 3.12. The native tests only need Rust. The PPO pilot runs on CPU and uses NumPy and PyTorch.

```powershell
cargo test --release --locked --manifest-path mode_a/sim/Cargo.toml
cargo build --release --locked --manifest-path mode_a/sim/Cargo.toml --lib --bin rules-fuzz
python -m pip install -r requirements-training.txt
python -B -m unittest mode_a.sim.test_ppo
```

To start a new pilot with parallel rules fuzzing, choose a fresh run directory and keep the terminal open.

```powershell
$run = 'runs/radiance-ppo-local'
python -B -u -m mode_a.ppo --run $run --games 100000 --interval 10000 --batch 48 --threads 4 --fuzz
```

From a second terminal in the repository root, check training and fuzzing independently.

```powershell
Get-Content runs/radiance-ppo-local/progress.json -Raw
Get-Content runs/radiance-ppo-local/fuzz.json -Raw
```

See the [PPO guide](mode_a/PPO.md) for pause, resume and checkpoint details. The trainer checks the simulator binary on resume. Windows locks the loaded library, so use a separate build directory for QA during training.

## Rules verification

For card interactions, the project prioritizes applicable [Riftbound FAQ](https://www.riftboundfaq.com/) rulings, then [Riot's rules and errata](https://playriftbound.com/en-us/rules-hub/) and the pinned card records. The [rules audit](mode_a/sim/RULES_AUDIT.md) documents the snapshot, registration corrections and limitations.

| Check | Recorded result |
|---|---|
| [Registration inventory](mode_a/sim/coverage.csv) | 347 identities across 29 lists, including runes and sideboards |
| [FAQ coverage](mode_a/sim/rules_matrix.csv) | 106 directly tested questions and 7 outside the pool across 49 matched pages |
| [Assertion execution](mode_a/sim/faq_assertions.tsv) | 118 assertion mappings verified across 42 reviewed questions |
| [Mutation testing](mode_a/sim/mutations.csv) | All 147 injected faults detected, including 98 spell-resolution omissions |
| [Rust test suite](mode_a/sim/tests) | 586 tests passed with ignored tests enabled |
| [Seeded fuzzing](mode_a/sim/FUZZING.md) | One sweep completed 1,682 games and 20,184 branches without a detected failure |

Direct coverage means a test checks the ruling's central outcome for the registered cards. Six selected core-rule rows remain partial, and 29 card-text updates are flagged for review. These checks do not certify tournament legality or every possible interaction.

Run the full suite and check the saved reports in isolated build directories.

```powershell
Push-Location mode_a/sim
cargo test --release --locked --target-dir target/qa-validation -- --include-ignored
python -B -m unittest test_rules_matrix
python -B rules_matrix.py --check --strict
Pop-Location
```

The matrix check reads the saved mutation results. To rerun all injected faults and regenerate the reports, follow the [mutation testing guide](mode_a/sim/RULES_MATRIX.md). The [simulator benchmarks](mode_a/sim/selfplay_bench.csv) measure native play and branching separately from neural network training.

## Irelia mirror and browser tools

The original Irelia workbench uses a separate Python rules engine and Gregg Keithley's [zero-core](https://github.com/greggg230/zero-core) search and policy/value network. The browser opponent uses Irelia checkpoints. The Radiance PPO model has no browser interface here.

With Python, Git and Node.js 20+ installed, run these commands from the repository root.

```powershell
python -m pip install -r requirements-training.txt
python scripts/bootstrap_zero.py
npm start
```

Open [Play the AI](http://127.0.0.1:5174/#ai) or the [training dashboard](http://127.0.0.1:5174/#training). Saved models and run history depend on local artifacts. Restarting the server clears in-memory games.

For opening hands, mulligans, draw odds, sideboard planning and the manual tabletop, use Node.js 20+ and run `npm run study`. Open [the study workspace](http://127.0.0.1:5173/). The manual tabletop leaves rules decisions to the players. Browser sessions are stored locally, and exported sessions can reveal both hands and deck order.

- **Training** · [Architecture](docs/solver-architecture.md) · [Reproduction](docs/training.md) · [Local and remote workers](docs/local-farm.md) · [GPU setup](docs/gpu-training.md) · [Elo tracking](docs/elo.md)
- **Checks** · `npm test` runs the JavaScript tests. `npm run test:engine` runs the Python engine tests. `npm run build` builds the static study UI.

## Sources and credits

Card data comes from [Riot's card gallery](https://playriftbound.com/en-us/card-gallery/) and errata. The original Irelia study includes [verified effects](research/verified-card-effects.json) and a [FAQ source index](research/audit/faq-source-index.json). [Delver Lab](https://delverlab.greggg230.com/) and [Stew](https://stew.greggg230.com/) inspired the workbench. See [third-party notices](third-party-notices.md).

RiftLab is an unofficial fan research project. Riot Games owns the Riftbound card names, images and text and does not endorse this project.
