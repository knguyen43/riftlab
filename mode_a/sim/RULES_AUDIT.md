# Radiance simulator rules audit

Scope covers all 29 frozen registrations, 28 legends, and 347 distinct identities. This is an independent comparison to rules sources within the project, performed by the implementing assistant. It has no judge sign-off.

## Evidence and limits

The [index](rules_index.csv) maps each name to its registration ranks, direct matches in the local [Riftbound FAQ](https://www.riftboundfaq.com/) snapshot, [text updates](https://www.riftboundfaq.com/rulings/card-text-updates), and files mentioning it in tests. It found 49 card pages and 29 errata matches, with overlap. A blank FAQ cell means no direct title match in this cache. Other pages may still discuss the card. A named test reference can be a fixture or a negative case. It does not prove every clause has an outcome assertion.

The audit uses the FAQ first and the [Riot core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) for general cases. The cached core rules are dated 2026-10-09. The supplied gallery and project overrides define the format. The audit did not revalidate the ban list, The Good Stuff domain override or Vex registration correction for a different event.

## Findings and regression coverage

[New tests](src/competitive/tests/audit.rs) state expected outcomes directly. They use both seats. The mechanics below were checked separately from the generated implementation inventory.

| Area | Finding and change |
|---|---|
| Setup, CR 113–117 and 488.5–7 | The opening hand was visible while choosing a battlefield. Both choices now commit before either hand is drawn. The test compares seat two's observation across all seat one choices. |
| Object identity, CR 124 | Not So Fast could treat a replayed card in the same slot as the original target. Check the stored incarnation. Movement on the board preserves the identity. |
| [Pridestalker](https://www.riftboundfaq.com/rulings/cards/pridestalker), CR 405.2 and 809.1.d | Mandatory targets cannot simply be skipped. A player may choose an enemy with Deflect and decline payment. A cost the player cannot pay also prevents finalization. The [Deceiver](https://www.riftboundfaq.com/rulings/cards/deceiver) copy trigger now checks Deflect payment as well. |
| Tokens, CR 185 and 350.2 | Played tokens bypassed unit and gear listeners. Run entry and play effects without marking a card play. Tests cover Pridestalker, Pit Crew, Riven readiness, Valley of Idols and Forecaster. Generic creation remains separate. |
| [Vex, Apathetic](https://www.riftboundfaq.com/rulings/cards/vex-apathetic) | The old scan used the opponent's physical slots and missed token plays. Check the current controller and battlefield position across all objects. A pending stun survives source removal and does not target. |

The setup test exercises 5,742 cases across 29 lists, two starting seats, nine field pairs and 11 legal mulligan masks. Both players use the same mask in each case. It checks opening hands, set-aside cards at the bottom, turn order, two versus three starting runes, and first draws. The metadata test reconciles every registration row with the pinned pool including dual types, costs, Might and Equipment tags. The pool also feeds generation, so this checks internal agreement only. Separate fixtures check all six rune domains, hold versus conquer, extra score attempts, combat wins, death triggers, movement, acceleration and conditional costs.

The Python comparison uses a test-only subclass in [verify.py](verify.py) to defer the legacy opening draw. The production Python engine was unchanged. Across 128 default Irelia games, 36,302 decisions matched on legal menus, both observations, transitions and game results. Agreement cannot reveal a shared rules mistake. Discard old battlefield-choice training samples that relied on seeing a starting hand.

See [cross-pool coverage](CROSS_POOL.md) for interaction limits. The large declaration sweep passes priority. It does not exhaust response permutations, layered control changes, arbitrary simultaneous costs or hidden-information strategy. No competitive strength inference follows from the random outcomes.

## Local targets, trash plays and turn order

These regressions cover both seats. Some tests use a full response chain and others change a single property of a constructed position to separate movement, removal, control changes and replay. Four current FAQ links below supplement the older offline index. They cover The Harrowing, Time Warp, Fiora and Illaoi.

| Evidence | Tested result |
| --- | --- |
| [Azir](https://www.riftboundfaq.com/rulings/cards/azir-sovereign), [Irresistible Faefolk](https://www.riftboundfaq.com/rulings/cards/irresistible-faefolk), [Star-Crossed](https://www.riftboundfaq.com/rulings/cards/star-crossed), CR 359.3.f and 811.1.d.3 | [Locality cases](src/competitive/tests/locality.rs) distinguish the battlefield Faefolk moved to from the current location of Vi, Volibear, Blitzcrank, Portable Portal and Chakram Dancer. Star-Crossed removes Volibear during combat. His trigger resolves without dealing local damage. Replaying the source does not restore it to the old ability. Tornado Warrior also requires its original hidden field. Janna cannot choose an enemy in the other player's base. |
| [The Harrowing](https://www.riftboundfaq.com/rulings/cards/the-harrowing), [Meticulous Restorationist](https://www.riftboundfaq.com/rulings/cards/meticulous-restorationist), CR 355.10, 383.3 and 403 | [Trash and Deathknell cases](src/competitive/tests/death_qa.rs) bind a public trash target before priority. The Harrowing finishes before the chosen unit's power payment. Removing that card and returning it to the trash breaks the reference. Initial optional triggers can be declined before responses. Fizz, Soulgorger, Shadow Clone and Matriarch check the chosen object again at resolution. Bomb Deathknells doubled by Karthus can target enemy units at the last location, never gear. |
| [Rift Herald](https://www.riftboundfaq.com/rulings/cards/rift-herald), CR 420.3 and 822.1 | When an effect independently instructs a play without fixing a location, Ambush adds locations. The Harrowing can play Grim Apothecary to base with no friendly units on a battlefield. Rengar using Ambush for Reaction timing still needs a qualifying battlefield. |
| CR 185.2.e, 186.1, 403-405 and 417 | [Rumble](src/competitive/tests/mech.rs) chooses the Mech before paying the recycle cost. The cost remains paid when countered or when the target leaves the trash. A recycled Sprite supplies its Might and disappears without adding a card to the deck. |
| [Akshan](https://www.riftboundfaq.com/rulings/cards/akshan-mischievous), [Relentless Pursuit](https://www.riftboundfaq.com/rulings/cards/relentless-pursuit), CR 718.3 and 718.5.e-g | [Equipment tests](src/competitive/tests/gear_qa.rs) return control of gear without removing it from a different bearer. They verify movement, Ganking, Guardian Angel, Battleaxe, and separate Equip and Forge actions when both decks use the same physical slot. |
| [Time Warp](https://www.riftboundfaq.com/rulings/cards/time-warp), CR 317.1.a, 391-393 and 735-738 | [Turn tests](src/competitive/tests/turn_qa.rs) distinguish independent copies from the FAQ's Repeat case. Extra turns preserve the regular turn that was due next. Peak and Battleaxe trigger together. Tornado Warrior creates a delayed disempower trigger bound to the original object. Creating it after the ending trigger point misses that point. |
| [Fiora](https://www.riftboundfaq.com/rulings/cards/fiora-victorious) and [Illaoi](https://www.riftboundfaq.com/rulings/cards/illaoi-prophet-of-the-great-kraken) | [Layer and damage cases](src/competitive/tests/locality.rs) check Shield, Deflect and Ganking through Stupefy and Forbidding Waste changes. They compare the two-Tentacle lethal wave during combat with the same damage outside combat. |

### Two seed ranges across all 29 registrations

Each range covers all 841 ordered pairings in both starting seats. The [seed offset](tests/support/mod.rs) changes deals and action sampling while keeping the sideboard and seating schedule fixed. Each range executed 31,008 games. The first 1,682 games in the extended registration sweep repeat its shorter test, leaving 29,326 distinct game seeds per range. The counts exclude fixtures and synthetic ability tests. The outcome assertions above check specific rulings. Branch counts below measure sampled execution coverage.

| Seed offset | Choice forks | Ordering branches | Response forks |
| ---: | ---: | ---: | ---: |
| 0 | 776,659 | 33,846 | 250,739 |
| 8,000,000 | 770,065 | 33,980 | 250,934 |

The rest of this audit reports the default seeds. To replay the second set, run these commands from `mode_a/sim` in PowerShell.

```powershell
$env:RIFTLAB_QA_SEED_OFFSET = "8000000"
try {
    cargo test --offline --locked --release --test choices --test competitive --test responses -- --include-ignored --nocapture
} finally {
    Remove-Item Env:RIFTLAB_QA_SEED_OFFSET
}
```

## Combat entry, scoring and trigger order

The following cases use the FAQ first, then the supplied card text and core rules where the FAQ has no specific ruling. The [combat tests](src/competitive/tests/designation.rs) include a legal Ride the Wind play and isolated fixtures for changes of control and repeated movement. All focused cases exercise both seats.

| Interaction | Expected outcome |
| --- | --- |
| [Kha'Zix](https://www.riftboundfaq.com/rulings/cards/khazix-mutating-horror) and [Temporal Breach](https://www.riftboundfaq.com/rulings/cards/temporal-breach), CR 323.2 and 383.4.e-f | A unit joining combat by movement checks its attack or defense trigger at cleanup. Record even a failed condition. Returning the same unit cannot retry the same role in that combat. A change of control can give it the other role. Replay creates a new object that can trigger again, leaves its equipment behind and allows Hall to choose the new unit. |
| [Abandoned Hall](https://www.riftboundfaq.com/rulings/cards/abandoned-hall) and [Astral Heron](https://www.riftboundfaq.com/rulings/cards/astral-heron), CR 383.3.d | [Counter and copy tests](src/competitive/tests/counter_qa.rs) check all six orders of Hall, Heron and Ravenbloom Student. Resolving a copy does not count as playing the first card. Counter chains include self-Defy against Lilting Lullaby and Abandon against Twilight Shroud from hand and trash. |
| [Sigil of the Storm errata](https://www.riftboundfaq.com/rulings/card-text-updates) and [Seraphic Wyvern](https://www.riftboundfaq.com/rulings/cards/seraphic-wyvern) | [Rune tests](src/competitive/tests/channel_qa.rs) require Sigil to recycle from the runes available at resolution, including a rune channeled in response. They also check stacked Wyverns, removal in response, depleted reserves and known bottom cards. |
| [Rift Herald](https://www.riftboundfaq.com/rulings/cards/rift-herald) and [Ezreal](https://www.riftboundfaq.com/rulings/cards/ezreal-prodigy) | [Location and cost tests](src/competitive/tests/roost.rs) distinguish prescribed base plays from Ambush permission. Dragon Roost can redirect a Dragon for the optional additional cost, even when held. Prodigy reduces that cost. Herald still requires Elder Dragon's printed power. |
| Blood Rush, Deflect and [Heisho](https://www.riftboundfaq.com/rulings/cards/heisho-shell-of-the-world) | Repeat and the first target must leave a payable complete declaration. Repeated choices pay Deflect twice unless waived. A later local target can waive a remote tax. |
| Skyfall of Areion, Nasus, Trinity Force and Illaoi, CR 470-473 | [Scoring tests](src/competitive/tests/scoring.rs) check that empowered Nasus can trigger on a hold with Skyfall. Two Skyfalls do not double that trigger. Players can order granted and native triggers together. Illaoi still scores when the final conquest point becomes a draw. |

The [ordering sweep](tests/choices.rs) used 3,364 games starting at seed 3,300,000. It covered all 841 ordered matchups twice per starting seat with sideboard variation. It encountered 7,850 trigger orders, 49 staged showdowns and 17 prompts in the guardian and death-replacement category. For every first choice it followed one line passing priority and one taking available responses until the next open window or game end. Across 33,846 branches it took 3,719 reactions, reached 9,998 further ordering prompts and checked 235,936 decisions against resampled hidden information. It compares the acting player's observations, legal choices and training menus and tests each selected action in both worlds. Later choices are sampled. These checks cannot establish that every resulting card effect is correct.

## Overlapping effects and target costs

The [control and copy tests](src/competitive/tests/succession.rs) exercise both seats. They include synthetic positions to isolate resolution from the timing and cost of creating the position. The conclusions below use the FAQ first and the core rules for the remaining cases.

| Interaction | Expected outcome |
| --- | --- |
| [Akshan, Mischievous](https://www.riftboundfaq.com/rulings/cards/akshan-mischievous) | The newest remaining control effect wins. Removing an older effect preserves a newer attachment. All six departure orders for three sources restore the starting controller. Replayed equipment starts fresh. |
| [Hidden Blade](https://www.riftboundfaq.com/rulings/cards/hidden-blade) | Distinguish an actual token kill from Smite banishment. Draw after a kill or a Guardian Angel rescue, but skip the draw when Smite replaces the kill with banishment. |
| [Shady Spectacles](https://www.riftboundfaq.com/rulings/cards/shady-spectacles) | Copy the source's current copyable identity. Intrinsic Sprite Temporary transfers while Mirror Image's separate grant does not. Detaching one equipment restores the newest remaining copy, even if its template left play. The tests also cover Bird Deflect, Mech, Packed Amphitheater and Decree of Unity. |
| [Heisho](https://www.riftboundfaq.com/rulings/cards/heisho-shell-of-the-world) and CR 359.3.e | Moonfall chooses the battlefield itself. Heisho waives remote Deflect. The field still needs a friendly unit at resolution, which can be a different unit. |
| [Repeated choices](https://www.riftboundfaq.com/rulings/cards/irelia-fervent), CR 809.1.c and 356 | Charge Deflect per choice. Heisho waives Deflect only. Sandswept Tomb reduces the combined cost. [Payment tests](src/competitive/tests/targeting_fees.rs) check exact and insufficient budgets, future mandatory hits, reversed order and Repeat. |
| Bellows Breath and Flash, CR 355.11.b.1 | When legal targets separate, choose a location and hit its full surviving group. Repeat has a separate group. [Resolution tests](src/competitive/tests/split_targets.rs) include 125 configurations per seat across base, three fields and removal. |
| CR 056.2, 186.1 and 422.4 | [Deck placement tests](src/primitives/interactions/placement.rs) check both owners' remembered positions after a borrowed card goes to the top or bottom. Departing tokens do not change deck memory. A facedown exit is revealed, while a private hand insertion can remain private. |

The [interactive-choice sweep](tests/choices.rs) visits every ordered matchup with each starting seat. For every reached menu outside main and priority windows it tries every offered action, including individual rune payments, on the actual and a resampled state. It follows forced choices and checks that exploring forks preserves the parent replay. These are execution and information checks. The focused tests above assert the intended rules outcomes.

The run covered 1,682 games, 254,974 menus of 22 kinds, 776,659 choices tested in both worlds and 305,293 forced continuations.

## Combat, replay and control changes

[Ten focused tests](src/competitive/tests/collisions.rs) exercise both seats. Some cases directly change control during priority to isolate resolution checks. They test the resulting state without asserting that every setup can occur in a registered game.

| Ruling | Verified behavior |
| --- | --- |
| [Elder Dragon](https://www.riftboundfaq.com/rulings/cards/elder-dragon), CR 467.2.c.3–10 | Assignment accounts for one lethal damage before moving to the next defender. Finite prevention raises the minimum. Counter Strike on a sole Tank absorbs the available assignment. Prevention is consumed when damage is applied. |
| CR 467.2.c.8–9 | With two ordinary defenders, Evelynn wearing Doran's Shield can receive damage first or last. The assigner cannot put her between them. |
| [Deathgrip erratum](https://www.riftboundfaq.com/rulings/card-text-updates) and [Mordekaiser ruling](https://www.riftboundfaq.com/rulings/cards/mordekaiser-twice-slain) | The Might grant depends on the targeted unit actually dying. A killed token and a token banished by Smite leave play differently even though they share a destination in storage. The draw is independent. |
| [Alpha Strike](https://www.riftboundfaq.com/rulings/cards/alpha-strike) and CR 359.3.e | Losing the friendly source prevents damage. Losing one enemy redistributes the damage. Riposte still counters without granting Might to a former ally. Volibear, Furious, Beast Below, Grim Apothecary and Irresistible Faefolk recheck controller restrictions. |
| [Temporal Breach](https://www.riftboundfaq.com/rulings/cards/temporal-breach) | Seed 1713534, step 90, response 108 exposed an unaffordable mandatory payment on a resampled branch. Returning Blazing Scorcher to its original Roost is free. Redirecting it from elsewhere uses the owner's optional additional payment. Thrill of the Hunt already permits any legal battlefield. |

The second response sweep uses eight new seeds per ordered matchup, four per starting seat. It chooses a non-resource response whenever available in each fork. At every branch step it compares observations and legal actions with a resampled world, then steps both with the selected action. Only the original fork continues. A fork must reach game end or a main window within 192 steps. A fork can include several chains, so reaction counts do not measure stack depth.

The forced-response sweep completed 6,728 games. It covered 66,729 priority windows and 83,844 response forks, including 12,231 face-down responses. It took 38,994 further responses, with at least two in 7,982 branches and a maximum of 7. All 694,488 branch steps and 694,488 hidden-world checks completed.

## Simultaneous deaths and nested chains

[Seven regression tests](src/competitive/tests/chains.rs) exercise both seats. Run them with `cargo test --offline --locked --lib tests::chains`.

| Case | Expected result |
| --- | --- |
| [Smite FAQ](https://www.riftboundfaq.com/rulings/cards/smite) and CR 372 | Declining Sett leaves Smite in force. Banishment gives no Deathknell. Choosing Guardian Angel instead kills the gear and lets Lingering Animus enter ready. |
| CR 373 and 373.1.a | Snapshot the lethal group. The turn player chooses among their replacement events first. A declined Sett offer waits for remaining replacements before ordinary death. |
| Lonely Poro and Guardian Angel | The other unit is back in base when Poro dies at the battlefield. Test both slot orders, lethal damage and The Ruination, and the resulting draw. |
| [Karthus FAQ](https://www.riftboundfaq.com/rulings/cards/karthus-eternal) | Simultaneous Karthus and Watchful Sentry deaths yield two separately resolving draws. Banishing Karthus first leaves one. Neither draw targets anything for Not So Fast. |
| Opposing Sentries | Players order their own triggers in turn order. All four stack before priority. |
| Defy responding to Defy over Discipline | Countering the first Defy preserves Discipline. Countering Discipline instead leaves the first Defy without a valid target. The exposed item determines priority. |
| Elder Dragon after Guardian Angel | Full healing clears the prior lethal damage. A later one-damage hit kills Dune Drake only if the opposing Elder Dragon is still active in this scenario. |

## Response and control-change audit

The [focused response tests](src/competitive/tests/response.rs) fork after declaration and inject state changes to isolate individual restrictions. Separate [integration tests](tests/responses.rs) reach reactions by playing legal actions.

* Under CR 359.3.e.2–5 and 811.1.d, recheck the original battlefield when a Hidden spell resolves. A unit can leave and return by moving. Leaving play and returning creates a new object. Check each target separately. This matters for [Temporal Breach](https://www.riftboundfaq.com/rulings/cards/temporal-breach), [Hidden Blade](https://www.riftboundfaq.com/rulings/cards/hidden-blade), Back Off, Wages of Pain, Smoke and Mirrors and Switcheroo. A failed Hidden Blade kill due to an illegal target gives no draw. Wages of Pain still creates Gold.
* [Elnuk Herd](https://www.riftboundfaq.com/rulings/cards/elnuk-herd) can target itself, including as the sole friendly unit. A hand play keeps its bonus. The face-down play recycles its source. Local Hidden play effects of Elnuk Herd, Kennen and [Bedeviling Stranger](https://www.riftboundfaq.com/rulings/cards/bedeviling-stranger) need the original source to identify the field at finalization and resolution.
* Check friendly and enemy restrictions again after control changes. After banishment, [Thrill of the Hunt](https://www.riftboundfaq.com/rulings/cards/thrill-of-the-hunt), Temporal Breach and Arcane Shift use the card's owner for replay. Retreat channels for that owner. Recycling a borrowed card must update the owner's bottom-of-deck information.
* Under CR 424, Stun removes combat damage contribution. A stunned unit can still move. Back Off, Vi and Kennen now respect this distinction. [Vex, Apathetic](https://www.riftboundfaq.com/rulings/cards/vex-apathetic) imposes a separate movement restriction on the player who played the unit. Removing Stun does not cancel that restriction.

The reaction sweep plays 13,456 games, covering each of 841 ordered matchups 16 times. At sampled priority windows it forks every legal response other than passing and ordinary rune actions. Each fork follows up to 48 choices or stops earlier at a main action window or game end. At every fifth branch step it resamples hidden information and compares the acting player's complete observation and legal menu. It also checks the original observation after exploring siblings. This detects crashes, stalls in the main game and information changes. It cannot certify every branch outcome or cover all possible response orders.

The rerun covered 133,065 priority windows and 166,895 forks, including 24,600 face-down responses and 45,151 further responses. All 1,336,026 branch steps and 337,418 hidden-world checks completed. The full suite passed 493 Rust tests and 13 Python tests. Run the reaction sweep alone with `cargo test --release --locked --offline --test responses -- --ignored --nocapture`.

## Simulator benchmark

The [release executable](examples/selfplay.rs) uses native registrations and deterministic play-biased random decisions. It encodes the acting seat at non-forced decisions and uses the compact training menu. Positive sample counts clone and randomize the hidden world for each branch, take a root action, play forced continuations and encode the next decision. Branches do not choose the actual move. This isolates simulator work and excludes neural inference, tree selection, backpropagation, storage and optimizer updates.

On the i7-12700K, the table uses medians of three runs per thread count. The zero-sample runs cover every ordered matchup twice. The short 32-sample scaling runs use the same 29 seeds, each list in seat one against the first registration. The full 32-sample validation below is the more representative measurement. Its additional equality checks consume time.

| Threads | Games/s without sampling | Decisions/s without sampling | Games/s with 32 branches on 29 seeds | Branches/s on 29 seeds |
|---:|---:|---:|---:|---:|
| 1 | 783.63 | 237,181 | 10.97 | 70,947 |
| 8 | 5,252.86 | 1,589,874 | 59.58 | 385,318 |
| 16 | 7,143.45 | 2,162,097 | 96.10 | 621,489 |

The verified full batch used the same seeds at each thread count. Each batch completed 1,682 games, 509,088 game decisions, 132,073 forced decisions, 12,064,480 sampled root branches and 3,936,342 forced transitions after branches. The runner requires exact acting-seat observation and compact menu equality before and after determinization at each sampled root. It checks legal steps and a terminal winner within 4,000 decisions. The samples are correlated, and menu equality cannot detect a leak present in both worlds.

| Threads | Full verified seconds | Games/s | Branches/s |
|---:|---:|---:|---:|
| 8 | 45.054 | 37.33 | 267,778 |
| 16 | 28.224 | 59.59 | 427,448 |

Sixteen threads achieved 1.60 times the throughput of eight on this workload. This is one full run per setting. Use 16 as a starting point for simulator workers and remeasure with an actual learner sharing the machine. [Raw timings](selfplay_bench.csv) include individual runs. These timings predate the response and control-change fixes.

## Reproduce from mode_a/sim

```powershell
cargo test --locked --offline --release -- --include-ignored --nocapture
cargo clippy --offline --all-targets -- -D warnings
python -B -m unittest discover -s ..
python -B rules_index.py --check
cargo build --release --locked --offline --example selfplay
$exe = ".\target\release\examples\selfplay.exe"
foreach ($threads in 1,8,16,16,8,1,8,1,16) { & $exe 1682 0 $threads }
foreach ($threads in 1,8,16,16,8,1,8,1,16) { & $exe 29 32 $threads }
& $exe 1682 32 8 1
& $exe 1682 32 16 1
```

The four positional arguments are game count, sampled branches per decision, worker threads and optional verification flag. The index check requires the local FAQ cache. The simulator and Rust tests run independently of that cache.
