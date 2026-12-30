# Cross-pool validation

The current Rust build implements 177 of the 347 names in the 29 registrations. The [list audit](coverage.csv) still blocks 24 registrations. #6 Nasus, #7 Vex, #9 Irelia, #18 Riven and #24 Lillia have complete native inventories. #69 Kai'Sa has three gaps. A research loadout can use individual implemented cards and legends without implying that the registration is legal.

## Latest interaction tests

The four batches after the first 113 identities add 64 more. The tests use the supplied gallery, [Riot core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) and card-specific FAQ rulings where available. The FAQ takes priority.

* [Riven](src/competitive/tests/exile.rs) covers equipment, alternate costs, the [Baron Pit](https://www.riftboundfaq.com/rulings/cards/baron-nashor), scoring and simultaneous lethal.
* [Spells](src/competitive/tests/spells.rs) covers [Hidden Blade](https://www.riftboundfaq.com/rulings/cards/hidden-blade), local targeting from Hidden, spell restrictions and extra turns.
* [Lillia](src/competitive/tests/bloom.rs) covers beginning phase triggers, temporary units, recycling and activated legends.
* [Nasus](src/competitive/tests/sands.rs) covers Empower and Risen Altar, Kayle's third activation, Sigil, simultaneous deaths, [Temporal Breach](https://www.riftboundfaq.com/rulings/cards/temporal-breach) on Rockfall Path, [The Empyrean](https://www.riftboundfaq.com/rulings/cards/the-empyrean) with zero and nonzero Power, separate damage instructions and Repeat.

The [extended sweep](tests/competitive.rs) completed 4,096 seeded games across 25 ordered pairings with sideboard changes, 1,234,724 decisions and 114,108 sampled worlds. These checks detect stalls, replay divergence and observation leaks in the sampled paths. They cannot measure strategic strength or certify tournament legality.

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

The [focused tests](src/competitive/tests/cross_pool.rs) assert changes in state. The [declaration matrix](src/competitive/tests.rs) uses synthetic board and chain contexts and branches through declaration choices in both seats. It passes priority and stops at the next open window. It skips pairs where both IDs predate the competitive extension. Its 49,552 contexts yielded 33,022 offers and 482,199 completed paths. A completed path checks execution, legal prompts and finite observations. It does not establish correct outcomes for every branch, reaction chain, ordering or combination of three or more cards.

The research observation tail now encodes nine legend identities, additional card and ability IDs, Empower levels and private Predict ordering. Its normalization changed. Treat previous research observations as a different schema. No training run or checkpoint was migrated.

## Reproduce from mode_a/sim

```powershell
cargo test --release --offline --locked -- --include-ignored --nocapture
cargo clippy --offline --all-targets -- -D warnings
python -B -m unittest discover -s ..
python coverage_plan.py --check
```
