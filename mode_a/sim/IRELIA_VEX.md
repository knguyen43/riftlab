# Irelia and Vex interaction audit

The saved placements are 9 for Irelia and 7 for Vex. Six and sixteen missing names overlap on three. All 19 entries below still need a card-specific implementation and end-to-end tests. One printing per name is sufficient for source review.

| Card | Printing | Registration | Dedicated FAQ found |
|---|---|---|---|
| An Offer You Can't Refuse | RAD-101/167 | Irelia and Vex | None in index |
| Astral Heron | VEN-044/166 | Vex | [Ruling](https://www.riftboundfaq.com/rulings/cards/astral-heron) |
| Bandle Scouts' Academy | RAD-157/167 | Vex | None in index |
| Bedeviling Stranger | RAD-107/167 | Vex | [Ruling](https://www.riftboundfaq.com/rulings/cards/bedeviling-stranger) |
| Crumbling Sands | VEN-039/166 | Irelia | None in index |
| Decree of Focus | VEN-040/166 | Vex | None in index |
| Fortified Position | OGN-279/298 | Vex | None in index |
| Gutter Guardian | RAD-103/167 | Vex | None in index |
| Hunters' Circle | RAD-163/167 | Vex | None in index |
| Hunting Blind | RAD-044/167 | Vex | None in index |
| Hush | RAD-041/167 | Vex | None in index |
| Janna, Savior | SFD-053/221 | Vex | None in index |
| Meditation | OGN-048/298 | Irelia | None in index |
| Mutated Mouser | UNL-036/219 | Vex | None in index |
| Pyke, Returned | UNL-145/219 | Irelia and Vex | None in index |
| Reckless Innovator | RAD-105/167 | Irelia and Vex | None in index |
| Sneaky Deckhand | OGN-176/298 | Vex | None in index |
| Vex, Cheerless | SFD-146/221 | Irelia | [Ruling](https://www.riftboundfaq.com/rulings/cards/vex-cheerless) |
| Vex, Gloomist | UNL-193/219 | Vex | None in index |

## Evidence and outstanding tests

The [FAQ index](https://www.riftboundfaq.com/) takes precedence for a directly applicable interaction. Check the [official rules hub](https://playriftbound.com/en-us/rules-hub/) and [October 9 core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) for remaining questions. An absent index entry does not exclude rulings on other pages.

* [Astral Heron](https://www.riftboundfaq.com/rulings/cards/astral-heron) and rule 420.4 distinguish finalization from successful resolution. [Generic tests](src/primitives/interactions/contracts.rs) cover both seats, a countered spell followed by a successful one, a copy inserted directly on the stack, and entry at base versus either battlefield. Still open are reactions before and after the trigger, losing the source, and which subsequent declaration consumes a discount under 420.5.
* [Bedeviling Stranger](https://www.riftboundfaq.com/rulings/cards/bedeviling-stranger) requires separate tests of hand versus hidden origin, battlefield and unit eligibility, an empty legal set, a target leaving, and crossing the unit threshold in either direction while responses resolve. See 811.1.d.3 and 359.3.e.2. These are unexecuted cases.
* [Vex, Cheerless](https://www.riftboundfaq.com/rulings/cards/vex-cheerless) requires comparing ordinary and hidden declarations for both controllers, inside and outside combat, with and without Deflect. Check the final payment after the ordering in 356.4. These are unexecuted cases.

Before marking any row ready, verify costs, legality, both players' views, every response window, replacement effects and the final state. Include sideboard variants and interacting effects across both registrations. A synthetic event test cannot certify an individual card.
