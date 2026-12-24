# Public Riftbound engine audit

Read-only source audit on 2026-11-29. No external code was executed or copied into this project. Presence of a card class is not proof that its rules are correct.

## Outcome

No audited public engine is immediately reusable as a complete, licensed implementation of the supplied mirror. The shortest existing-engine route would be permission/license clarification for AlphaRune plus four missing card implementations and targeted validation. Otherwise a fresh game engine is needed; Gregg's licensed search/training infrastructure does not supply Riftbound transitions.

| Repository | Revision / license | Practical fit |
| --- | --- | --- |
| [chorlick/alpharune](https://github.com/chorlick/alpharune) | `ec90f0fed002aed374d06249fa95e83e3cfbd386`; README says **License: TBD**, no root LICENSE | Substantial C++20 simulator and OpenSpiel wrapper; source classes found for 26 of the 30 identities after normalizing the Irelia legend to Blade Dancer. Four Radiance cards in this list lack implementation classes. Do not vendor or execute as an assumed open-source dependency without a license/permission. |
| [jungaustin/riftbound-rl](https://github.com/jungaustin/riftbound-rl) | MIT learning-side repository | README explicitly says its rules engine is private and the repository cannot run by itself. PPO approach, not Gregg's AlphaZero loop; no public engine to adapt. |
| [bryanjiang15/RiftUnbound](https://github.com/bryanjiang15/RiftUnbound) | `5dfb75c43f0fb3b3f91fd151e8b23b72722fabc9`; GPL-3.0 | Godot/GDScript engine with 77 card records across six card files. Only 7 of the 30 identities appear, and neither Irelia card exists. GPL license provides a reuse path under its terms, but the card/rules extension and language bridge make this a larger integration than its card-count headline suggests. |

## Exact supplied-list coverage

AlphaRune file names and types were read from the Git tree at the pinned revision. RiftUnbound names were compared against actual flattened records from `Data/Cards/{units,spells,gear,legends,battlefields,runes}.json`.

| Card | AlphaRune source class | RiftUnbound card record |
| --- | --- | --- |
| Irelia, Blade Dancer | Yes, `src/cards/legends/0555_blade_dancer.cpp`; SFD-246 showcase of same legend | No |
| Irelia, Fervent | Yes | No |
| Battle Preparations | **Missing** | No |
| Boots of Swiftness | Yes | No |
| Charm | Yes | Yes |
| Defiant Dance | Yes | No |
| Defy | Yes | Yes |
| Discipline | Yes | Yes |
| Edge of Night | Yes | No |
| Evelynn, Entrancing | Yes | No |
| Find Your Center | Yes | Yes |
| Flash | Yes | No |
| Guardian Angel | Yes | No |
| Hunker Down | **Missing** | No |
| Orianna, Exquisite | **Missing** | No |
| Ride the Wind | Yes | No |
| Scuttle Crab | Yes | No |
| The Good Stuff | **Missing** | No |
| Tideturner | Yes | No |
| Twilight Shroud | Yes | No |
| Vex, Apathetic | Yes | No |
| Abandoned Hall | Yes | No |
| Sunken Temple | Yes | No |
| Targon's Peak | Yes | Yes |
| Calm Rune | Yes | Yes |
| Chaos Rune | Yes | Yes |
| Abandon | Yes | No |
| Adaptatron | Yes | No |
| Not So Fast | Yes | No |
| Star-Crossed | Yes | No |

## Validation required even after integration

AlphaRune's README describes deterministic seeded games; cloneable OpenSpiel states; turn phases; FEPR chain resolution; gear; keywords; replacement effects; and MCTS/ISMCTS baselines. Those are useful architectural signals, not independently verified guarantees. Its own engine-gap report includes Defy and Flash; current source appears to contain more detailed implementations than those abbreviated report entries, so the report may be stale. Re-run its tests and coverage tool and add exact mirror interaction fixtures before relying on it.

For this list, fixtures should cover Irelia choose and ready triggers, Blade Dancer optional payment and exhaustion, Deflect, counter-spell targeting/cost caps, equipment attachment/death/replacement behavior, response timing, Show Off effects, combat damage assignment, movement, and battlefield scoring/final-point rules. A training run over an inaccurate simulator learns that simulator's errors.

## Primary sources

- [AlphaRune README at pinned revision](https://github.com/chorlick/alpharune/blob/ec90f0fed002aed374d06249fa95e83e3cfbd386/README.md), including license and build dependencies.
- [AlphaRune card source tree](https://github.com/chorlick/alpharune/tree/ec90f0fed002aed374d06249fa95e83e3cfbd386/src/cards).
- [AlphaRune known-gap report](https://github.com/chorlick/alpharune/blob/ec90f0fed002aed374d06249fa95e83e3cfbd386/docs/card-coverage/engine-gap.json).
- [Riftbound RL README](https://github.com/jungaustin/riftbound-rl/blob/main/README.md), including private-engine dependency.
- [RiftUnbound README at pinned revision](https://github.com/bryanjiang15/RiftUnbound/blob/5dfb75c43f0fb3b3f91fd151e8b23b72722fabc9/README.md).
- [RiftUnbound card records](https://github.com/bryanjiang15/RiftUnbound/tree/5dfb75c43f0fb3b3f91fd151e8b23b72722fabc9/Data/Cards).
- [RiftUnbound GPL-3.0 license](https://github.com/bryanjiang15/RiftUnbound/blob/5dfb75c43f0fb3b3f91fd151e8b23b72722fabc9/LICENSE).

AlphaZero-style training is a separate dependency from the simulator. Generic algorithms may be implemented afresh from their published descriptions or reused from an appropriately licensed library. An unlicensed simulator's source should not be copied merely because its repository is publicly readable.
