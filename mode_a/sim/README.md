# RiftLab native simulator

See the [29-deck audit and self-play benchmark](RULES_AUDIT.md) for source coverage, corrected setup, edge cases and reproduction commands.

See the [generic effect engine guide](EFFECTS.md) for programs, host adapters, replay and exhaustive choice tests.

This Rust crate adapts the supplied Irelia simulator and its initial 30 pinned identities, including battlefields, runes and sideboard. It runs independently of the Python engine. Python is used for tests against the old engine, metadata generation and optional training. Production jobs, checkpoints, the practice page and Elo are unchanged.

See [native effect primitives and current validation](PRIMITIVES.md) for scripted games and the [registration and resource report](POOL.md) for the tournament inputs.

## Competitive pool audit

The [list report](coverage.csv) counts every starting card and sideboard identity for each of the 29 placements. The inventory has 1,408 local gallery records grouped by 1,103 names, including tokens and variant printings. This is an inventory, not a legality determination. All 347 required names matched and have native implementations. See the [cross-pool validation report](CROSS_POOL.md) for tested cases and limitations. The [Irelia and Vex report](IRELIA_VEX.md) covers #9 and #7. Use catalog::missing_effects(rank) before attempting a research matchup.

In competitive action windows, equipment you control from the other player's deck uses `BORROWED_EQUIP + slot` (1400-1439) and `BORROWED_FORGE + slot` (1440-1479). The slot is its physical index within that player's 40 cards. This distinguishes it from your own card at the same index. Use the legal menu for the current decision. The action count and observation width are unchanged.

Four additional spells from the local snapshot are available via Rust Loadout::replace_main(slot, name). They are En Garde, Gust, Rebuke and Switcheroo. The method enforces slot, recognized effect and copy constraints for the supplied registration. It does not validate general tournament deck identity. Use Game::feature_count(). Extended mirror fixtures need 8,516 floats. Competitive registrations use EFFECT_FEATURES (16,384 floats). These research fixtures are isolated from the legacy Python adapter. The first 30 IDs remain stable. Regeneration requires the local research/tmp/gallery.json snapshot. Run generate.py followed by catalog.py, then cargo fmt and the checks below.

For interactions, use a directly applicable Riftbound FAQ ruling first, then Riot's [rules and errata](https://playriftbound.com/en-us/rules-hub/) and the pinned local card records. [Gust](https://www.riftboundfaq.com/rulings/cards/gust) informed the Scuttle Crab trigger persistence test. [Switcheroo](https://www.riftboundfaq.com/rulings/cards/switcheroo) informed the fixed-delta and lost equipment test. Core Rules 359.3.e and 434 inform target rechecks and swaps. En Garde and Rebuke use local card text and the general rules. See [expansion tests](src/expansion.rs). The 40 extended random games check execution and observation safety. Neither these games nor catalog matching prove every interaction. The large stress and Python comparison below cover the original registration.

## Fuzz rules interactions

Run `.\mode_a\sim\fuzz.ps1` from the repository root for a fresh sweep of all 29 registrations in both starting seats. The [fuzzing guide](FUZZING.md) explains how to replay a failure, change the search budget, and run the independent chain and payment tests.

## Run locally

From the RiftLab root in PowerShell, use the project-local Rust toolchain or a normal Cargo installation.

```powershell
.\mode_a\sim\check.ps1 -Compare 64 -Stress 10000 -TrainSmoke
```

The Rust crate uses the standard library. The comparison requires NumPy and the existing Python reference. The optional training check needs PyTorch and the existing zero-core checkout. Close processes using the native DLL before rebuilding on Windows. On Linux run these from the repo root with a recent stable Rust toolchain.

```sh
cargo build --release --manifest-path mode_a/sim/Cargo.toml
cargo test --release --manifest-path mode_a/sim/Cargo.toml
cargo run --release --manifest-path mode_a/sim/Cargo.toml --bin stress -- 10000
python -m mode_a.sim.verify 64
python -m unittest mode_a.sim.test_verify
python -m mode_a.sim.smoke
```

## Interfaces

- [Game](src/engine.rs) starts with simultaneous battlefield selection implemented as two private choices, then mulligans. Use Game::new(seed) or Game::deal(seed, first_seat, &lists). Query to_move(), prompt_name() and legal(), then step(action). Invalid IDs leave the game unchanged. Keep seed, deal settings and checked actions to replay. A rules fault invalidates the sample. Never infer an outcome from a step cap.
- [Series](src/series.rs) handles untimed best of three. Use Series::new(seed, first_seat), read series.game() and submit through series.step(). After a win use series.next(seed, first_seat, [swaps0, swaps1]). Supply both private plans together as slices of original zero-based main and side slot pairs. Each plan starts from registration. The match removes each player's used fields and ends at two wins. The host decides authorized first seat according to the event. Tournament clocks, draws, penalty rulings and human adjudication are outside this wrapper.
- [Observation](src/view.rs) uses the supplied reference v4 seat-relative 8,192 floats and 2,048 possible action IDs. Give the actor only its own masked tensor and menu. Keep full state, Debug output, seed, private setups and replay logs server-side. Search clones can sample unknown cards and runes via determinize. This samples hard constraints for a fixed list. It does not model uncertainty about other registered decks.
- [Training](src/training.rs) exposes a separate action set. It merges same-domain rune choices only within the same readiness and resource operation and protects referenced runes. Physical options remain available through legal(). No search is needed at singleton choices. Use the supplied [smoke example](smoke.py) for forced-action handling and terminal labels.
- [Python adapter](native.py) uses the release library in target/release. It supports single-game default lists with first_player and optional compact_runes. The [generalist adapter](../generalist.py) uses separate registered deals and actor-only observations for the [PPO pilot](../PPO.md). The native Rust API also exposes sideboard swaps and Series. Only clone() creates independent handles. The existing canonical v5 training stack uses different features and should not load these v4 rows or weights.

```python
from mode_a.sim.native import Game
g = Game(seed=42, config={"first_player": 0, "compact_runes": False})
print(g.to_move, g.legal())
g.step(40)
x = g.encode(g.to_move)
world = g.clone()
world.determinize(g.to_move, 200)
```

## Evidence from December 23, 2026

- 57 native tests in debug and release. Coverage includes 80,000 small resource configurations, 2,048 target configurations and 2,450 combat combinations. Clippy passed with warnings denied.
- [Matched comparison](verify.py) checked 64 games and 17,610 decisions. Both players' pre-action tensors, ordered legal IDs, actor, chance keys, final scores and winners matched the supplied reference. Cloned search worlds preserved the acting seat's view on sampled turns. These games used the original main deck and alternating first player.
- Reference Python replay measured 2,431 and 2,412 steps/s, native via Python 25,452 and 25,297 steps/s. Timings bracketed both native runs with reference runs. This covers legal enumeration, transitions and chance keys, excluding tree search, network inference and learning. The comparison is against riftbound_zero.game, not an optimized production farm.
- Native stress completed 10,000 games with 2,257,776 decisions, including 149,459 forced choices. Different runs took 3.24 to 4.73 seconds. This synthetic workload varies sideboards, uses a simple action sampler, encodes nonforced positions and omits neural inference. Throughput varies with load.
- The isolated training example completed a 32-simulation self-play game, skipped search at 46 forced choices, trained on 105 rows and applied a finite optimizer update in memory. It saves no model and gives no evidence of playing strength.

## Limits and next gate

Reference parity can preserve reference bugs. The interaction scope follows [the supplied rules specification](../../research/engine-rules-spec.md) and [pinned effect metadata](../../research/verified-card-effects.json). In particular The Good Stuff uses the project's Chaos override. The native effects module adds incarnation checks for source-bound effects to avoid applying an old trigger to a returned and replayed source. Not So Fast now checks object identity across zone changes. Battlefield selection now precedes the opening draw. The test-only Python oracle adjusts its opening draw to follow this order and processes Guardian Angel replacements before simultaneous unmodified deaths (CR 373.1.a).

All 29 [Mode A tournament lists](../starting_lists.json) load in the Rust research simulator. The tests cover every ordered matchup, including mirrors. This build does not cover the entire gallery or establish a competitive ranking. Before drawing conclusions from self-play, review the limitations in [cross-pool validation](CROSS_POOL.md) and validate policy inputs against gameplay traces. Extend only with reviewed effects, targeting, legality, feature slots and paired tests. Regenerate the supplied metadata using python mode_a/sim/generate.py and rebuild after any pinned input change. Review the active tournament rules and set-specific errata before changing the format version.
