# Executable rules matrix

From mode_a/sim with Python 3.10+ and Cargo on PATH, run

```powershell
python -B rules_matrix.py --mutate
python -B -m unittest test_rules_matrix
```

The first command rebuilds the mutation evidence, runs the full Rust library suite including ignored tests, and writes the two reports. Use a separate checkout for concurrent edits. It leaves the production target and training processes alone.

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

The [FAQ](https://www.riftboundfaq.com/) takes precedence over the [core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf) for this project. The snapshot covers 49 title-matched pages. Direct means a test exercises the question's central outcome. Partial means a related scenario or only part of the ruling is checked. Outside means an example depends on a card outside the registrations. Gap means no witness. --strict fails on partial or gap FAQ rows and intentionally fails today. Review scopes manually when changing assertions or updating sources. This is not exhaustive cross-card coverage.

## Fault model

[mutations.py](mutations.py) instruments a disposable copy. Each run activates one change in a fresh process after a clean baseline. The 98 spell mutants bypass resolution one spell at a time. Another 29 faults change individual rules, including visibility, targeting, cost, movement and replacement logic. The shared category includes card-specific branches and is not attributed to individual decks. Each mutation uses the fast library suite, excluding ignored tests and three longer sweeps. Missing sites, crashes, timeouts and inconsistent counts fail the run. Unreached and surviving changes fail --strict. To investigate one spell, run

```powershell
python -B mutations.py --only "Eclipse" --strict
```

This writes target/mutations.csv without replacing the full report. Add a focused assertion, demonstrate the failure, then rerun the full campaign. Detecting every selected fault cannot establish correctness for unmutated behavior.
