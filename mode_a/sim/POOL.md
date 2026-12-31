# Radiance card pool

The Rust [pool module](src/pool.rs) indexes the six-set local gallery snapshot through Radiance. It covers 1,408 printing IDs and 1,103 name groups, including tokens, helper objects, alternate prints and banned cards. It does not include a Legacy release. The pool supports deck research across all 58 legends. The simulator supports 332 identities.

## Commands

From the RiftLab root in PowerShell after a release build, run

```powershell
$pool = ".\mode_a\sim\target\release\pool.exe"
& $pool audit
& $pool list 9
& $pool resources 9
& $pool resources .\mode_a\sim\irelia.txt
& $pool card "SFD-225*/221"
& $pool candidates "Irelia, Blade Dancer"
& $pool deck .\mode_a\sim\irelia.txt
& $pool ready .\mode_a\sim\irelia.txt
```

Use [irelia.txt](irelia.txt) as a text input template. The lookup accepts a full name, gallery ID or public code. The candidates command lists main-deck options by name, type, domains and native support. A candidate must still fit slot, signature, and copy limits in the finished deck. To rebuild, run [check.ps1](check.ps1). The compiled tool uses the embedded TSV snapshots and works offline.

An audit's errors field lists structural problems. Its missing field lists names without effect implementations. A zero exit code for a deck audit means it passed the structural checks. To create a Rust simulation, use pool::loadout(text) and propagate any failure before calling Game::deal. No placeholder effects are assigned. The current adapter preserves each registered champion and battlefield roster and requires ten sideboard slots. A structurally valid tournament list can have fewer. Research-only effects need the expanded observation format in the [simulator guide](README.md).

Use `ready` before scheduling games. It calls the native loadout adapter and exits with 0 for an accepted deck, 1 for a rejected deck, or 2 for a usage or file error. It checks implementation availability and adapter constraints. It cannot certify gameplay correctness.

## Validation scope

The checks cover section sizes, types, selected champion tag, domains, distinct battlefields, aggregate named copies, the three-signature limit and matching legend tags, and the pinned November 23 1v1 ban set. The signature check conservatively counts all registered signature cards including sideboard. Special extra-legend construction is flagged for review. Card-specific exceptions and future formats need separate validation. This is a research screen, not judge certification.

The [Riot rules hub](https://playriftbound.com/en-us/rules-hub/) shortens one banned name to Dreaming Tree. The [FAQ printing record](https://www.riftboundfaq.com/card/ogn/292/the-dreaming-tree) identifies The Dreaming Tree as OGN-292/298. The Python and Rust checks now handle both names.

[OpenRift's public API](https://openrift.app/developers) supplied the structured metadata cross-check. The local IDs and names come from the supplied gallery snapshot. [pool.tsv](pool.tsv) stores the name, public codes, types, supertypes, domains, tags, energy, power, might, might bonus, copy override and extra-legend count. Empty numeric fields mean unavailable or inapplicable. Nine unmapped printings represent seven additional helper/token names. They are excluded from registration. [fetch_metadata.ps1](fetch_metadata.ps1) optionally refreshes the metadata cache and regenerates pool.tsv. Review the diff and rerun the tests before changing a pinned experiment.

## Results

All 29 registrations pass structural screening. They require 347 distinct names. [Coverage by placement](coverage.csv) shows which of the 15 unsupported names occurs in each list. The signed-delta and other gameplay checks in the simulator are separate from registration tests. No all-card gameplay or interaction certification follows from these results.

## How to read the resource report

The resources command accepts a placement number or a structurally valid list file. It returns tab-separated fractions for every chosen champion, main and sideboard row. For a given number of fresh, ready runes, the engine counts which of the 4,096 physical reserve subsets can cover that one base bill. The denominator for each column counts only subsets of that size. A ready rune can contribute energy before it is recycled for power.

A blank printed power field counts as zero. A multi-domain cost with no split in the metadata uses an optimistic wildcard estimate, labeled in the output. Nineteen distinct names use this estimate in the pinned lists. There is no assumption about drawing the card, prior spending, targets, opponent actions, reductions or the probability of winning. Use these numbers to find resource constraints for further testing. They cannot establish that a play or a deck is legal in a match.

The [registration tests](src/pool/resources.rs) independently check all 761 row profiles and 13 reserve sizes against hypergeometric counts. [Payment tests](src/primitives/tests.rs) exercise both seats through native rune choices on the complete fresh reserve. Runtime readiness still goes through the separate ready command.

## Current registration coverage

The [native registration tests](tests/competitive.rs) exercise 27 lists in both seats. [Coverage planning](coverage_plan.py) combines the saved [paper forecast](../field.csv) with the [remaining gaps](coverage.csv). Run `python mode_a/sim/coverage_plan.py --check` from the repository root to validate the [results](coverage_plan.csv). The NA objective gives these examples.

| Registration ranks | Additional identities | NA proxy | US proxy | 500+ events proxy |
|---|---:|---:|---:|---:|
| 1 2 3 4 5 6 7 8 9 15 17 18 24 29 30 60 65 69 145 194 201 237 265 270 302 338 358 | 0 | 75.41% | 90.00% | 72.68% |
| 1 2 3 4 5 6 7 8 9 15 17 18 24 29 30 60 65 69 145 194 201 237 261 265 270 302 338 358 | 6 | 76.68% | 90.15% | 74.13% |
| 1 2 3 4 5 6 7 8 9 15 17 18 24 29 30 60 65 69 135 145 194 201 237 261 265 270 302 338 358 | 15 | 79.61% | 92.08% | 77.46% |

The search enumerates feasible subsets up to 100 distinct missing names. It charges once for each shared name, including runes, legends, battlefields, and sideboard slots. Each name has equal cost. Actual development time can differ considerably. Each budget is optimized independently, so a larger budget may replace a list. The [cross-pool report](CROSS_POOL.md) describes the new interaction checks.

These percentages measure the forecast share represented by the chosen list proxies. Two Kennen variants split that legend's weight evenly. The two Master Yi legends remain separate. Unknown and unrepresented decks keep their mass outside the calculation. All 29 proxies together cover 79.61% of this frozen NA forecast. Newly supported registrations still need interaction audits and match tests. The Vex list uses the [documented correction](../README.md). Do not transfer these numbers to a new release or use them as win rates.
