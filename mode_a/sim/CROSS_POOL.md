# Cross-pool validation

The [list audit](coverage.csv) finds native implementations for all 347 identities across 29 registrations. Complete inventories include #1 Kennen, #2 Sett, #3 Rek'Sai, #4 Azir, #5 Kennen, #6 Nasus, #7 Vex, #8 Fiora, #9 Irelia, #15 Draven, #17 Diana, #18 Riven, #24 Lillia, #29 Master Yi, Wuju Bladesman, #30 Ornn, #60 Kha'Zix, #65 Rengar, #69 Kai'Sa, #135 LeBlanc, #145 Evelynn, #194 Ezreal, #201 Lucian, #237 Viktor, #261 Seraphine, #265 Pyke, #270 Volibear, #302 Jax, #338 Rumble, #358 Lux. A research loadout can use individual implemented cards and legends without implying that the registration is legal.

## Latest interaction tests

The [fuzzing results](RULES_AUDIT.md#stateful-rules-fuzzing) cover independent payment and chain checks alongside stateful branches through all 29 lists. See [instructions and replay](FUZZING.md).

The [latest rules checks](RULES_AUDIT.md#pending-plays-damage-and-combat-results) cover pending units, simultaneous replacements, damage sources, combat results, overlapping payments, Burn Out and hidden information. The [three seed ranges](RULES_AUDIT.md#three-seed-ranges-across-all-29-registrations) cover every ordered matchup in both starting seats. The separate short-deck fixtures force near-exhaustion.

The [local targets and trash audit](RULES_AUDIT.md#local-targets-trash-plays-and-turn-order) includes responsive removal, mixed equipment controllers, extra turns, delayed triggers and the timing of trash choices and costs. The same test harness supports a second seed range while preserving matchups and starting seats.

The [combat and ordering audit](RULES_AUDIT.md#combat-entry-scoring-and-trigger-order) covers mid-combat arrivals, replay, simultaneous scoring, spell copies, late rune choices, Dragon Roost and repeated target costs. The [ordering sweep](tests/choices.rs) follows both passive and active responses after each sampled ordering or replacement choice.

The [overlapping effects audit](RULES_AUDIT.md#overlapping-effects-and-target-costs) covers control, copied abilities, deck memory, split target groups and repeated costs. The [interactive-choice sweep](tests/choices.rs) exercises intermediate prompts across both starting seats.

The [combat and replay audit](RULES_AUDIT.md#combat-replay-and-control-changes) covers conflicting assignment requirements, prevention, controller changes, token death and optional Dragon Roost payments. The [nested response sweep](tests/responses.rs) follows priority branches until a main window or game end across all 841 ordered pairings.

The [simultaneous death and chain tests](RULES_AUDIT.md#simultaneous-deaths-and-nested-chains) check replacement choices, Deathknell ordering, gear deaths, healing and nested counters from both seats.

The [response audit](RULES_AUDIT.md#response-and-control-change-audit) supplements the pass-only declaration matrix with actual priority branches.

[Audit regressions](src/competitive/tests/audit.rs) cover setup, token listeners, control changes, Deflect payments, targeting, score events and printed costs. The [rules index](rules_index.csv) maps registrations to cached FAQ pages and named test references. References include fixtures and do not imply complete outcome coverage.

The tests use the supplied gallery, [Riot core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) and card-specific FAQ rulings where available. The FAQ takes priority.

* [Riven](src/competitive/tests/exile.rs) covers equipment, alternate costs, the [Baron Pit](https://www.riftboundfaq.com/rulings/cards/baron-nashor), scoring and simultaneous lethal.
* [Spells](src/competitive/tests/spells.rs) covers [Hidden Blade](https://www.riftboundfaq.com/rulings/cards/hidden-blade), local targeting from Hidden, spell restrictions and extra turns.
* [Lillia](src/competitive/tests/bloom.rs) covers beginning phase triggers, temporary units, recycling and activated legends.
* [Nasus](src/competitive/tests/sands.rs) covers Empower and Risen Altar, Kayle's third activation, Sigil, simultaneous deaths, [Temporal Breach](https://www.riftboundfaq.com/rulings/cards/temporal-breach) on Rockfall Path, [The Empyrean](https://www.riftboundfaq.com/rulings/cards/the-empyrean) with zero and nonzero Power, separate damage instructions and Repeat.
* [Kai'Sa](src/competitive/tests/kaisa.rs) covers spell-only power for printed costs, Flow and Deflect, optional saving of the legend, discard timing and attacker-only Assault. Kai'Sa supplies a symbol during payment. The simulator does not offer pre-floating restricted power outside a spell payment.
* [Evelynn and Master Yi](src/competitive/tests/hunt.rs) covers revealed-hand choices, multi-domain cards, the first Hidden play on either turn, K'Sante, Startipped Peak, the [Rengar Ambush erratum](https://www.riftboundfaq.com/rulings/card-text-updates), Hunt thresholds and Rampage. Alpha Strike uses rule 355.14 for split damage. Choose targets on declaration and allocate damage using current Might during resolution. A reduction in available damage may force dropping targets.

* [Rengar and Draven](src/competitive/tests/wild.rs) covers mandatory Pridestalker choices, Thrill of the Hunt, Faefolk contest order, Kha'Zix checking isolation on designation, Quick-Draw, conditional counters and the observation regression at seed 1285.

* [Jax and Volibear](src/competitive/tests/storm.rs) covers two equipment transfer prices, Quick-Draw, Weaponmaster, Lucian's first conquest, a local targeting discount, Portable Portal, renewable energy, Elder Dragon damage and Furious split damage.

* [Lux and Sett](src/competitive/tests/light.rs) checks resource restrictions, Trifarian Captain recycling and reveal, Zaun Punk, free Call to Glory, [Sett's updated rescue](https://www.riftboundfaq.com/rulings/card-text-updates) and [Mordekaiser's discard before responses](https://www.riftboundfaq.com/rulings/cards/mordekaiser-dominating).

* [Kha'Zix and Ezreal](src/competitive/tests/void.rs) covers XP activation costs, Shadow Clone combat, Deflect Birds, face-down recall, discarded spells and units, repeated targeting and optional discounts. The [Rift Herald FAQ](https://www.riftboundfaq.com/rulings/cards/rift-herald) permits declining a private hand search. The [Arcane Shift FAQ](https://www.riftboundfaq.com/rulings/cards/arcane-shift) permits returning the last unit to its held battlefield. Tests check both seats. Dragon Roost overrides and every possible interaction with nested effects remain unverified.

* [Kennen tests](src/competitive/tests/tempest.rs) exercise both registrations, including [Flow timing and Minefield](https://www.riftboundfaq.com/rulings/cards/kennen-storm-of-shuriken), [Ruined Monastery without a discard](https://www.riftboundfaq.com/rulings/cards/ruined-monastery), temporary Empower, token counting, and movement and ownership after Kharox steals a unit. Physical card slots preserve original ownership. The board uses current control. Not all stolen activated abilities or combinations of control changes have been verified.

* [Grand Duelist](src/competitive/tests/duel.rs) checks the Mighty threshold at cleanup, XP equipment costs, Poppy, Riposte, [Sacrifice payment and Deathknell ordering](https://www.riftboundfaq.com/rulings/cards/sacrifice), and [Akshan control](https://www.riftboundfaq.com/rulings/cards/akshan-mischievous). Transient threshold crossings between cleanups and overlapping control effects are not fully covered.

* [Diana tests](src/competitive/tests/moon.rs) check the [Lunari erratum](https://www.riftboundfaq.com/rulings/cards/diana-lunari) on payment before priority, ordering before attack triggers, Predict and public revelation. Both seats exercise showdown-only energy, Moonfall, the Bay and all three Hwei discard types. Mega-Mech is a printed 7-energy, 8-Might Mech with no rules text in the supplied gallery.

* [Lucian tests](src/competitive/tests/pursuit.rs) cover [Relentless Pursuit movement before attachment](https://www.riftboundfaq.com/rulings/cards/relentless-pursuit), Skyfall, Trinity Force, stacking Assault, changing Might before resolution, and Trapping Grounds at two versus three excess damage.

* [Rumble tests](src/competitive/tests/mech.rs) check repeated Mech bonuses, Vision, Ganking duration, unit-gear entry, Battleaxe end conditions, matching equipment controllers, and trash replay discounts. The Lunari tests also cover recycling a private spell before revealing the replacement.

* [Pyke tests](src/competitive/tests/harbor.rs) cover named tags from the local pool, Bomb chains, recall, additional Fury, spell modes and the revised Death from Below replay. Tag handling for generated tokens is partial.

* [Viktor tests](src/competitive/tests/gray.rs) cover the [Deathgrip replacement ruling](https://www.riftboundfaq.com/rulings/cards/mordekaiser-twice-slain) with Guardian Angel, [Shady Spectacles](https://www.riftboundfaq.com/rulings/cards/shady-spectacles) copying printed stats and Mech identity without buffs, and recruit exclusions. Multiple simultaneous copy layers and all copied token traits remain unverified.

* [Ornn tests](src/competitive/tests/smith.rs) cover restricted gear power, Veiled Temple detachment, solo combat, trash retrieval, top-four choices and optional costs.

* [Azir tests](src/competitive/tests/soldier.rs) check [Sovereign’s battlefield at resolution](https://www.riftboundfaq.com/rulings/cards/azir-sovereign), optional token ready choices, equipment play, movement, Ashe’s delayed return and observation encoding during Arise.

* [Rek’Sai tests](src/competitive/tests/burrow.rs) check [Smite replacement order](https://www.riftboundfaq.com/rulings/cards/smite) with Guardian Angel, the revised reveal and banish sequence, repeat, recruit locations, Marai damage and turn-based death conditions.

* [Seraphine tests](src/competitive/tests/song.rs) exercise Encore in both selection orders, [Seraphine’s lethal snapshot](https://www.riftboundfaq.com/rulings/cards/seraphine-not-alone), exhaust costs, Seal of Unity, Jayce and Vanguard Armory.

* [LeBlanc tests](src/competitive/tests/mirror.rs) distinguish target removal before and after [Deceiver’s reflexive choice](https://www.riftboundfaq.com/rulings/cards/deceiver), use [Mirror Image errata](https://www.riftboundfaq.com/rulings/card-text-updates), and cover Spectacles detachment, Temporary suppression, [Karthus and simultaneous deaths](https://www.riftboundfaq.com/rulings/cards/karthus-eternal), [Restorationist after Ruination](https://www.riftboundfaq.com/rulings/cards/meticulous-restorationist), Monument, Energy Conduit, Clocktower Guardian and Sprite Queen.

The regular sweep plays both starting seats for every ordered matchup (1,682 games). It checks that each game produces a winner within 4,000 decisions, that legal actions replay, and that sampled hidden worlds preserve the acting player's observation.

The [extended sweep](tests/competitive.rs) completed 4,096 seeded games across 841 ordered pairings with sideboard changes, 1,250,529 decisions and 115,559 sampled worlds. These checks detect stalls, replay divergence and observation leaks in the sampled paths. They cannot measure strategic strength or certify tournament legality.

## Earlier cross-pool additions

**Battlefield (13)**  Forbidding Waste · Frozen Fortress · Grove of the God-Willow · Heisho, Shell of the World · Minefield · Ornn's Forge · Packed Amphitheater · Rockfall Path · Seat of Power · Trifarian War Camp · Vilemaw's Lair · Void Gate · Windswept Hillock

**Gear (3)**  Doran's Blade · Hand Hammer · Soul Sword

**Legend (4)**  Lux, Lady of Luminosity · Master Yi, Wuju Bladesman · Riven, The Exile · Rumble, Mechanized Menace

**Rune (4)**  Body Rune · Fury Rune · Mind Rune · Order Rune

**Spell (12)**  Avalanche · Falling Comet · Flurry of Blades · Hextech Ray · Mobilize · Punch First · Raucous Anthem · Supernova · The Ruination · Thermo Beam · Unchecked Power · Unyielding Spirit

**Unit (24)**  Blazing Scorcher · Demacian Diplomat · Draven, Showboat · Dune Drake · Dunebreaker · Ember Monk · Ferrous Forerunner · Fiora, Victorious · Herald of Scales · Honest Broker · Kadregrin the Infernal · Kinkou Initiate · Lecturing Yordle · Legion Rearguard · Noxus Hopeful · Pit Crew · Plundering Poro · Pouty Poro · Ravenbloom Student · Ruin Runner · Seraphic Wyvern · Soaring Scout · Treasure Hunter · Watchful Sentry

## Evidence

Use [Riftbound FAQ](https://www.riftboundfaq.com/rulings/card-text-updates) first for specific rulings and [Riot's core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) for general procedures. Printed identities, stats, domains, tags and abilities came from the supplied gallery. Equipment can have separate attached effects.

| Reference | Checked behavior |
|---|---|
| [Heisho](https://www.riftboundfaq.com/rulings/cards/heisho-shell-of-the-world) | Star-Crossed can choose a remote Vex without extra power when the friendly target is local. Defiant Dance allows either selection order and still taxes all-remote choices. |
| [Seraphic Wyvern](https://www.riftboundfaq.com/rulings/cards/seraphic-wyvern) | Extra runes enter exhausted during normal channeling. Mobilize draws only when its original one-rune instruction fails. Tests vary available runes and Wyvern count. |
| [Temporal Breach](https://www.riftboundfaq.com/rulings/cards/temporal-breach) | Rockfall Path blocks unit play destinations, including hidden units. Movement remains possible. Temporal Breach itself remains unsupported. |
| [Meticulous Restorationist](https://www.riftboundfaq.com/rulings/cards/meticulous-restorationist) | Raucous Anthem affects the units present at resolution. Play listeners follow resolution. The test uses Ravenbloom Student and a later entrant. Restorationist itself remains unsupported. |
| Core 190.6 and 315.2 | Frozen Fortress can remove a defender before hold scoring. |
| Core 356 and 812 | Accelerate precedes the Dragon discount floor. Legion uses another finalized card, distinct from a generated token. |
| Core 420.4 and 478.4 | Completed plays trigger listeners. A defending Fiora loses Shield, Ganking and Deflect together when her enabling buff goes away. |

The [focused tests](src/competitive/tests/cross_pool.rs) assert changes in state. The [declaration matrix](src/competitive/tests.rs) uses synthetic board and chain contexts and branches through declaration choices in both seats. It passes priority and stops at the next open window. It includes the original card set and derives battlefield coverage from the catalog. Its 201,872 contexts yielded 145,538 offers and 1,593,146 completed paths. A completed path checks execution, legal prompts and finite observations. It does not establish correct outcomes for every branch, reaction chain, ordering or combination of three or more cards.

For generated units, a negative identity feature records the copied printed definition as -(index + 1) / 347. The Temporary flag includes Sprites and Reflections that gained the ability. Generated copies of other generated objects can still share a feature value. The research observation tail also encodes legend identities, additional card and ability IDs, Empower levels and private Predict ordering. Its normalization changed. Treat previous research observations as a different schema. No training run or checkpoint was migrated.

## Reproduce from mode_a/sim

```powershell
cargo test --release --offline --locked -- --include-ignored --nocapture
cargo clippy --offline --all-targets -- -D warnings
python -B -m unittest discover -s ..
python coverage_plan.py --check
```
