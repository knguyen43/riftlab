# Irelia and Vex interaction audit

The native Rust simulator accepts saved placements **9 Irelia** and **7 Vex**, including their champions, battlefield choices, reserves and ten-card sideboards. The registrations had six and sixteen gaps respectively, with three shared names. All 19 now have [native handling](src/competitive.rs). The project retains the documented Vex list correction and the existing Chaos interpretation of The Good Stuff.

## Play or reproduce a match

This Rust example uses the checked registration adapter. Supply the event's starting seat, submit only actions from `series.game().legal()` through `series.step(action)` and call `series.next` with both sideboard plans after a game. For an isolated game use `Game::deal` with the same two loadouts. The project’s existing mirror DLL and web trainer remain separate.

```rust
use riftlab_sim::{pool, Series, EFFECT_FEATURES};
let lists = pool::registrations();
let decks = [9, 7].map(|n| pool::loadout(&lists[&n]).unwrap());
let series = Series::registered(42, 0, decks).unwrap();
assert_eq!(series.game().feature_count(), EFFECT_FEATURES);
assert_eq!(series.game().legal(), &[40, 41, 42]);
```

From the repository root, use stable Rust with Cargo. The test data is tracked. No network or gallery download is required.

```powershell
cargo test --offline --release --manifest-path mode_a/sim/Cargo.toml -- --include-ignored --nocapture
python -B -m unittest discover -s mode_a
python -B mode_a/sim/coverage_plan.py --check
```

## Evidence and scope

I used the supplied gallery for the printings and abilities, with the pinned pool for card type, printed costs, domain and might. The gallery has inconsistent type tags for An Offer You Can't Refuse, Hunting Blind and Hush. Each directly applicable [FAQ ruling](https://www.riftboundfaq.com/) takes priority. The [FAQ errata](https://www.riftboundfaq.com/rulings/card-text-updates) corrects two of these 19 cards. Janna can heal even when no enemy is chosen. Heron's discount expires at turn end. The other checks draw on the [Riot rules hub](https://playriftbound.com/en-us/rules-hub/) and [October 9 core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf). An empty FAQ entry means no dedicated page was found in the index.

| Card | Printing | Registration | Dedicated FAQ found | Tested behavior |
|---|---|---|---|---|
| An Offer You Can't Refuse | RAD-101/167 | Irelia and Vex | None in index | Gear on either side, attachment cleanup, invalidated target and ownership of exhausted Gold. Rules 185 and 187.5. |
| Astral Heron | VEN-044/166 | Vex | [Ruling](https://www.riftboundfaq.com/rulings/cards/astral-heron) | First completed card, self-entry, movement, counter, losing the source, responding before the discount, expiry and single use. Rules 420.4–5. |
| Bandle Scouts' Academy | RAD-157/167 | Vex | None in index | Hiding at this field, pending trigger, exhausted Gold and no same-turn hidden play. Rules 811 and 187.5. |
| Bedeviling Stranger | RAD-107/167 | Vex | [Ruling](https://www.riftboundfaq.com/rulings/cards/bedeviling-stranger) | Hand and hidden origin, paired battlefield and unit, four-unit threshold in both directions, optional return and lost bindings. Rules 355, 359.3.e and 811.1.d.3. |
| Crumbling Sands | VEN-039/166 | Irelia | None in index | Spell serial, other enemy spells finalized this turn, and failure to counter when only the target was played. Rule 420.4.b. |
| Decree of Focus | VEN-040/166 | Vex | None in index | Requires an enemy Fury threat. Neither list contains Fury. Synthetic fixtures cover a threatening spell, combat and a lost threat. |
| Fortified Position | OGN-279/298 | Vex | None in index | Defender controls the trigger. Target choice, shield stacking, combat expiry and combat damage ordering. Rules 383.4.f and 814. |
| Gutter Guardian | RAD-103/167 | Vex | None in index | Hidden from hand or board for Show Off, self-exclusion, reveal visibility, decline and flexible power. Rules 832 and 135.2.e.5. |
| Hunters' Circle | RAD-163/167 | Vex | None in index | Field-specific payment legality, turn player, once per field, open placement, gear and movement-spell destinations. |
| Hunting Blind | RAD-044/167 | Vex | None in index | Deploy at either field, moving an enemy, losing the gear, defense bonuses and kill on opposing hold. Rules 830 and 814. |
| Hush | RAD-041/167 | Vex | None in index | Spell-only eligibility and printed power threshold, including counter windows. Rule 426. |
| Janna, Savior | SFD-053/221 | Vex | None in index | Reaction entry, zero or one movement target, healing on decline, no available target, target departure and changes of location. |
| Meditation | OGN-048/298 | Irelia | None in index | Optional exhaustion, no ready unit, one or two draws and a cost that remains paid after a counter. Rule 356.2. |
| Mutated Mouser | UNL-036/219 | Vex | None in index | Shield with multiple sources, expiration and Tank assignment before ordinary targets. Rules 814–815. |
| Pyke, Returned | UNL-145/219 | Irelia and Vex | None in index | Hidden play, Backline, enemy death, simultaneous lethal, replacement, multiple copies and reset. Rules 323.4, 383.3.e and 826. |
| Reckless Innovator | RAD-105/167 | Irelia and Vex | None in index | Accelerate price, exhausted entry versus becoming exhausted, Gold and paid draw branches. Rules 805 and 383.3. |
| Sneaky Deckhand | OGN-176/298 | Vex | None in index | Open, occupied and controlled locations, discount eligibility and staging. Rule 170.11.c. |
| Vex, Cheerless | SFD-146/221 | Irelia | [Ruling](https://www.riftboundfaq.com/rulings/cards/vex-cheerless) | Friendly and enemy modifiers, combat status, face-down spell versus unit, Deflect and cost floors. Rules 356 and 809. |
| Vex, Gloomist | UNL-193/219 | Vex | None in index | Hold, optional exhaustion and draw, preventing repeated use while exhausted, and avoiding Irelia-specific triggers. Rule 383.3. |

## What passed

* [Focused checks](src/competitive/tests.rs) exercise both seats and include 4,096 small inventories and costs checked against an independent enumeration of legal power balances. Interactions with older cards include [Vex, Apathetic](https://www.riftboundfaq.com/rulings/cards/vex-apathetic), Deflect, Guardian Angel and hidden Switcheroo.
* The declaration matrix covered 2,760 fixture contexts from the two lists. It found 1,786 offers and completed 4,210 paths. It varies opposing board and chain objects and branches through offered choices until the next open window, passing priority. Some states are synthetic. Named assertions test specific responses and expected results.
* The [best-of-three tests](src/series.rs) exercise both mirrors and both seating orders, both starting players, and all nine opening field combinations. They force scores to isolate match transitions, verify sideboard changes and check that hidden field samples respect previously used fields.
* The [extended registration sweep](tests/competitive.rs) replayed 4,096 full games, 1,124,260 decisions and 104,050 sampled search worlds with alternating seats and varied sideboards. It checks termination, deterministic replay, legal IDs and the actor's masked observation.

This is a bounded regression suite. It cannot establish every reachable chain, every sideboard permutation, all sequences of optional responses or tournament adjudication. Seeded action selection is for finding engine defects. Its winners give no estimate of deck strength. No production learning or Elo job is part of these checks.
