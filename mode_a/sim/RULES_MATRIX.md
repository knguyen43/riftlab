# Executable rules matrix

From mode_a/sim with Python 3.10+ and Cargo on PATH, run

```powershell
python -B rules_matrix.py --mutate --strict
python -B -m unittest test_rules_matrix
```

The first command rebuilds mutation evidence, runs the full Rust library suite including ignored tests, checks execution of reviewed assertions, and writes the two reports. Use a separate checkout for concurrent edits. It leaves the production target and training processes alone.

- [Deck report](deck_matrix.csv) counts distinct registered names, question scopes, errata to review and detected spell deletions by tournament registration rank. Rank is an ID, not a sequential row number. A question follows the FAQ page's card. Its other participants need not be in the same deck.
- [Rules report](rules_matrix.csv) resolves [hand-maintained cases](rules_cases.tsv) to passing Rust tests. Start with the FAQ rows, then the selected core rule examples. Inventory tests check printed metadata and setup for 347 names including runes. Errata links are review items. Neither group establishes effect correctness.
- [Mutation evidence](mutations.csv) lists the tests that detected each fault. The same test can cover several rules. Its detection of a fault does not prove every related ruling.

## Verification

```powershell
python -B rules_matrix.py --check
python -B rules_matrix.py --check --check-sources
python -B rules_matrix.py --strict
cargo test --offline --locked --release --target-dir target/qa-validation -- --include-ignored
```

By default the matrix reruns the Rust library tests and reads the last saved mutation evidence. Rerun with --mutate after engine or test changes. --check compares generated reports with disk. --check-sources also needs the local research/tmp/faq cache and checks the card index and question anchors, not changed answer wording. Use --log with a complete successful Cargo log from the same revision to avoid running the Rust suite twice. The last Cargo command includes integration tests.

The [FAQ](https://www.riftboundfaq.com/) takes precedence over the [core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) for this project. The snapshot covers 49 title-matched pages. Direct means a test exercises the question's central outcome. Partial means a related scenario or only part of the ruling is checked. Outside means an example depends on a card outside the registrations. Gap means no witness. The current snapshot has 106 direct FAQ rows and seven outside the registrations. Strict mode fails on partial or gap FAQ rows. The selected core-rule rows remain partial. Review scopes manually when changing assertions or updating sources.

## Checking assertion execution

The [assertion list](faq_assertions.tsv) binds the 42 formerly partial questions to 118 specific checks across 40 tests. Run `python -B faq_probes.py` for this check alone. Strict mode runs it even with --log. [The probe script](faq_probes.py) compiles a disposable copy with a marker immediately after each selected assertion. It fails if the question loses its linked test, a selected assertion changes or its branch never executes. The occurrence column distinguishes repeated assertions in the same function. A marker shows execution at least once, without implying every branch or both seats passed through it.

The checks cover the registered examples. The Smite ruling exercises Guardian Angel, and the prevented Temporal Breach replay exercises Rockfall Path. The other examples involving Zhonya's Hourglass, Tactical Retreat and Brynhir Thundersong are outside this pool. The 64 previously direct questions continue to use passing test references. This report does not establish exhaustive cross-card coverage.

## Fault model

[mutations.py](mutations.py) instruments a disposable copy. Each run activates one change in a fresh process after a clean baseline. The 98 spell mutants bypass resolution one spell at a time. Another 49 faults exercise individual rules. These include the original 29 sites and three new groups.

| Prefix | Count | Examples |
| --- | ---: | --- |
| permanent- | 8 | Astral Heron, Vex movement restriction, Ezreal discounts, Wyvern bonus |
| replace- | 7 | Guardian gear death, healing and recall, Smite ordering, Sett, batch and layer replacement |
| order- | 5 | Turn priority, oldest batch, chosen trigger, controller grouping, replay timing |

The replay fault forces a new play ahead of older triggers. Its regression test requires an earlier target choice before the replay location and a later trigger afterward.

The shared category includes card-specific branches and is not attributed to individual decks. Each mutation uses the fast library suite, excluding ignored tests and three longer sweeps. Missing sites, crashes, timeouts and inconsistent counts fail the run. Unreached and surviving changes fail --strict. To investigate one spell, run

```powershell
python -B mutations.py --only "Eclipse" --strict
```

This writes target/mutations.csv without replacing the full report. Add a focused assertion, demonstrate the failure, then rerun the full campaign. Detecting every selected fault cannot establish correctness for unmutated behavior.
