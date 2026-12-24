# From Rift Lab to a trained Irelia mirror solver

Rift Lab includes an experimental Python rules engine for the pinned mirror and imports the actual zero-core reference MCTS and residual policy/value network. The FAQ-first audit upgraded the engine to `irelia-reference-0.4`, feature revision 4; runs 001 through 003 use superseded rules and are rejected. Compatible checkpoints from serial run004 and the farm runner can be served in the browser. The [rules audit](rules-audit.md) records passing conformance cases, measured coverage, source links and limits. See [training.md](training.md) for the independent headless runner and artifact formats. The original manual tabletop remains separate.

The [farm runner](local-farm.md) now adds parallel spawned CPU processes, optional authenticated remote PC leases, checkpoint distribution and inference probes, durable per-game results, replay validation, and canonical seed ordering before central optimization. It records additional execution-source provenance while preserving the reference engine/search/network/trainer fingerprints. This is a Python implementation; the native Rust boundary below remains future work.

## What the reference projects actually do

The [Delver Lab](https://delverlab.greggg230.com/) is an analysis client over a rules engine and trained checkpoints. Its public client exposes position selection, evaluation, parameter sweeps, paired candidate playouts, lookahead, jobs, saved scenarios, and play against a network. Evaluation compares raw policy priors, network value, one-ply values, and searched options. Playouts reuse the same hidden-card deals across candidates, then play both seats to terminal positions. This requires a working engine and network behind the UI; a plausible-looking percentage is not a substitute.

[Stew](https://stew.greggg230.com/) reports recorded training and evaluation. Pairing specialists train by self-play, deck networks learn from their specialists, and a main network learns from the deck networks. Its dashboard reports generation progress, matchup results with standard errors, Elo comparisons, and observed sideboard changes split by play/draw. It is a reporting layer over actual run artifacts, not a generator of illustrative learning curves.

The primary engineering sources are public and MIT-licensed:

- [zero-core README](https://github.com/greggg230/zero-core/blob/main/README.md): shared Rust MCTS, batched self-play driver, Python/PyTorch training, evaluation, and dashboards.
- [zero-core new-game guide](https://github.com/greggg230/zero-core/blob/main/docs/new_game.md): game-repository layout, bindings, package registration, and required tests.
- [SearchGame contract](https://github.com/greggg230/zero-core/blob/main/crates/search/src/game.rs): the actual Rust interface a new game must implement.
- [Search documentation](https://github.com/greggg230/zero-core/blob/main/docs/search.md): decisions, chance/revelation keys, determinization, driver protocol, and search behavior.
- [MTG Zero README](https://github.com/greggg230/mtg-zero/blob/main/README.md): an example game engine, action layer, encoding, pinned mirror list, and training presets.
- [MTG Zero engine documentation](https://github.com/greggg230/mtg-zero/blob/main/docs/ENGINE.md): the reference engine's implementation and experiments; Magic-specific logic cannot be reused as Riftbound rules.

## Proposed `riftbound-zero` boundary

The study app and `riftbound_zero` package are separate. `third_party/zero-core` is pinned to `9538e15d1b1239e5ea49570b23e39713dcbd4363`; its Python `zero.mcts` and `zero.net.Net` are imported without modifications. The current backend uses the reference Python search over a cloneable Python environment. The Rust/PyO3 boundary below remains the planned throughput upgrade, not an implemented native adapter.

```text
versioned card/rules data + fixed Irelia list
                 |
       deterministic Rust engine
                 |
       Riftbound SearchGame adapter
          /                 \
PyO3 -> Python/PyTorch    position/replay API -> Rift Lab
          |
self-play -> training -> held-out evaluation -> checkpoint
```

The minimum adapter contract includes a parsed matchup specification; seeded game creation; player to move; stable legal-action IDs (`u16`); action application; terminal results; fixed-width, viewer-specific state encoding; and hidden-information resampling. The real trait also provides optional hooks for sparse/token encodings, external bots, auxiliary beliefs, replay data, and chained episodes. A new game only needs the relevant hooks; it must satisfy their invariants.

Recommended API shapes for later app integration:

| Endpoint                   | Contract                                                                                                    |
| -------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `GET /engine/capabilities` | Engine revision, rules/data versions, supported cards and mechanics, known unsupported cases.               |
| `POST /positions/validate` | Validate an imported state; return structured violations or an explicitly unsupported result.               |
| `POST /positions/actions`  | Viewer-safe observation and legal actions with stable IDs and readable labels.                              |
| `POST /positions/step`     | Apply one action to a versioned position; return its next observation, public events, and replay reference. |
| `POST /analysis/jobs`      | Immutable position, checkpoint, seed set, hidden-information assumptions, and search budget.                |
| `GET /analysis/jobs/:id`   | Progress and results with engine/model provenance, samples, timing, and uncertainty where applicable.       |
| `GET /runs/:id`            | Recorded configuration, metrics, checkpoints, and evaluations read from actual run artifacts.               |

Do not send an opponent's private hand to the browser during hidden-information play. Analysis must distinguish open-information positions, uniformly sampled unseen cards, user-pinned assumptions, and learned beliefs. Their answers are different experiments.

## Data and engine work required

1. **Freeze the matchup.** Preserve the supplied legend, chosen champion, main deck, rune pool, battlefields, and sideboard for both seats. Store card IDs and print-independent canonical names; fingerprint the complete list. Record main-deck and champion-zone counting conventions explicitly.
2. **Version authoritative inputs.** Resolve current text, costs, types, domains, keywords, and errata for every distinct card in the list, with source URLs and a rules revision. Card text alone is not executable behavior. Implement each effect and target restriction explicitly; unsupported effects must stop execution.
3. **Implement all decisions.** Setup, play order, battlefield choice, shuffle/draw/mulligan, rune resources and payment, phases, movement, scoring and final-point rules, priority/focus, response chains, combat, triggers, replacements, gear, hidden zones, and the listed cards' interactions. Best-of-three adds between-game sideboarding and setup choices.
4. **Preserve information boundaries.** Seed every random event. Encode only what the viewer knows. Determinization must preserve public cards, known reveals, observed history, counts, and the viewer's own private cards. Separate public chance keys from information revealed to only one seat.
5. **Define actions and observations.** Every player choice must be representable, including targets, modes, payment, ordering, and optional choices. Version action IDs and feature layouts so checkpoints cannot silently load against incompatible engines.

## Phased acceptance checklist

- [x] **Study tools:** exact probability calculations have small, hand-checkable cases; sampling preserves deck counts; sideboard exchanges preserve the pool; manual replays reproduce their recorded states. No playing-strength claims.
- [x] **Finite rules conformance basis:** implement the pinned pool and necessary core rules with card-level and interaction fixtures. Check conservation, deterministic replay, terminal scoring, priority/chain transitions and seeded random-game invariants. The FAQ audit is extensive but does not certify every possible history or replace independent judge review.
- [ ] **Search adapter:** implement `SearchGame`; verify legal actions and viewer features remain invariant under hidden resampling. Check chance/revelation keys and Rust/Python search parity using zero-core's tools.
- [x] **CPU reference run:** complete actual zero-core reference MCTS -> self-play -> policy/value optimization -> held-out evaluation -> checkpoint save/load with restored optimizer/RNG state. The native PyO3 package/driver is still future work. Label startup results as experimental, not trained expertise.
- [x] **Historical baseline evaluation:** evaluate against uniform legal actions and previous checkpoints with alternating seats and paired seeds/deals. Log sample size, draws, failures, truncations, confidence intervals, and exact engine/deck/model revisions. Repeat on new compatible checkpoints before making strength claims.
- [x] **Bounded development training run:** launch from a pinned checkout; retain configuration, training data provenance, metrics, logs, and checkpoints. Decide a compute budget from measured throughput. No fabricated progress or extrapolated Elo.
- [ ] **Position analysis:** wire validated states and legal actions into the web app, then add real priors, values, search visits, parameter sweeps, and paired terminal playouts. Surface unsupported positions and failures explicitly.
- [ ] **Match training:** add and test best-of-three, sideboard and battlefield decisions before reporting learned sideboard choices. Expand beyond the mirror only after the mirror's engine and evaluation are stable.

The most important dependency is the deterministic, tested game engine. Reusing zero-core supplies search and training infrastructure; it does not supply Riftbound rules or make an untrained model a solver. Even a well-trained mirror specialist should be described by its measured results rather than as a mathematically solved game.
