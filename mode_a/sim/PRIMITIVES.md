# Native research effects

The 29 saved tournament registrations pass the structural screen. They use 347 distinct names. The native registry recognizes 34 of them. **313 identities remain unsupported, and zero complete registrations can play.** Keep the readiness check in front of any matchup experiment. Never simulate a missing ability as a blank card.

The [coverage plan](POOL.md) counts shared identities once. The smallest initial target is placement 9 with six gaps. Adding placement 7 brings the union to 19 gaps and represents 12.08% of the pinned North American forecast using one list per legend here. This prioritizes engineering work. It says nothing about win rate.

## Run a scripted game

See [the public Rust examples](tests/scripted.rs) for working single-game and best-of-three fixtures. See [the program guide](EFFECTS.md) for nested choices.

1. Supply two trusted `Setup::new(program, table)` values to `Game::scripted_deal` or `Series::scripted`. Use `Setup::EMPTY` for a seat with no setup. Each table maps numeric keys to static Rust programs. Both mulligans finish before the first seat's setup, the other seat's setup and the first turn-start notification. Each new game runs both setups again.
2. Use `Game::research_deal` for an empty research game. At a neutral main window, `effect_branch` runs a program on an independent copy. No player action or DLL input can inject a program.
3. Drive the game through `to_move`, `legal` and `step`. Allocate observations with `feature_count()`. Original rows have 8,192 floats, extended mirror fixtures use 8,516 and scripted games use 16,384. Keep the row types and checkpoints separate. The Python DLL uses the original mirror.
4. Give the actor only its own observation and available actions. Clone before calling `determinize` for the acting seat. The sampler assumes a fixed registration. Use `training_actions` to merge equivalent unreferenced runes. Skip search for a single choice. Discard a failed or unfinished game before assigning labels.

## What to test when adding a program

| Contract | Relevant tests |
|---|---|
| Nested control, saved targets, changing actors, source identity, hidden hand and deck knowledge, position changes and stack redirection | [Interactive effects](src/primitives/interactions.rs) |
| Numeric and random choices, payment, hidden zones, group movement, targeting, timing, scoring, source expiry and counter boundaries | [Transition contracts](src/primitives/interactions/contracts.rs) |
| Trigger ordering, 31 event types, visible last-known attributes and private draws | [Event tests](src/primitives/interactions.rs) and [listener implementation](src/primitives/watchers.rs) |
| Main, action and reaction timing, combined costs, reserving sources, rechecking targets and use limits | [Activated abilities](src/primitives/ability_tests.rs) |
| Six domains, wildcard costs, generated units, gear and combined pieces | [Resource and piece tests](src/primitives/tests.rs) and [single-use supplies](src/primitives/supplies.rs) |
| Alternate prices, stat changes, prevention, replacements, attachments, combat and expiration | [Interactions](src/primitives/interactions.rs) and [modifier lifetimes](src/primitives/layers.rs) |

Immediate signals run inside the program. A watch creates a pending ability that follows ordering and priority. A saved object that leaves and reenters cannot be affected through its old handle. Recheck affected instructions independently. Test a missing target, an unaffordable payment and each player's view of every private choice.

There are 48 simultaneous generated slots, eight visible counter channels per object, 128 listeners and 128 granted ability slots. Programs have a 4,096-instruction budget across prompts. A turn allows 4,096 listener emissions. An advance allows 2,000 automatic steps. The observation omits private program memory and bounds stack summaries. A new mechanic can require new model features even if it executes correctly.

## Reproduce the checks

From the project root with Rust and Python installed, run the following in PowerShell. The first command also needs the local Python reference and its training dependencies. The smoke check updates an in-memory model only.

```powershell
.\mode_a\sim\check.ps1 -Compare 128 -Stress 100000 -TrainSmoke -Sweep
python -B -m unittest discover -s mode_a
python -B mode_a/sim/coverage_plan.py --check
python -B mode_a/sim/compare_revision.py --revision 291258b --games 4096 --paired-games 6000
```

For a standalone Rust check use `cargo test --offline --release --manifest-path mode_a/sim/Cargo.toml -- --include-ignored`. The optional [sweep](src/primitives/stress.rs) plays 29 × 29 reserve combinations with both starting seats. Only the reserve compositions come from the tournament lists. The fixture uses supported physical cards and synthetic abilities. The sweep completed 1,682 games, 581,223 decisions, 35,150 activations and 45,471 sampled worlds. It checks deterministic replay, menu legality, finite observations, actor information, attachments and resource conservation.

The original mirror stress test completed 100,000 games and 22,453,900 decisions. The Python comparison matched 128 games and 36,302 decisions. The isolated training smoke check produced 105 rows and skipped search at 46 forced decisions. These checks establish compatibility and basic execution. They cannot adjudicate disputed interactions or establish playing strength.

The [revision comparison](compare_revision.py) compiles a trusted local Git revision and the working tree. It compares legal and compact menus, both observations, outcomes and sampled search worlds. The optional benchmark warms both binaries, reverses execution order across two blocks and reports median decisions per second. It omits tree search, network calls and optimization. Compare timings within a single run.
