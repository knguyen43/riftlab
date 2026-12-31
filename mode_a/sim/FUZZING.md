# Rules fuzzing

Run from the RiftLab root in PowerShell. The wrapper uses the project Rust toolchain if present. It runs locally with Cargo offline and leaves training, checkpoints and Elo alone.

```powershell
.\mode_a\sim\fuzz.ps1
```

Each invocation prints a fresh starting seed. The default 1,682 games cover all 841 ordered pairs of the 29 frozen registrations in both starting seats, including mirrors. The schedule repeats after 1,682 games. Decks can use zero to ten sideboard exchanges without reusing a slot. The generator keeps the supplied champions, fields and rune pools. It does not certify that a sideboard plan is tournament legal.

To rerun the same campaign or try a deeper one, keep the seed, game count, branch settings and git revision together.

```powershell
.\mode_a\sim\fuzz.ps1 -Seed 93000000
.\mode_a\sim\fuzz.ps1 -Seed 91000032 -Games 6728 -Branches 8 -Depth 64
.\mode_a\sim\fuzz.ps1 -Seed 1798753078463 -Games 10000 -Branches 12 -Depth 96
.\mode_a\sim\fuzz.ps1 -Seed 1798753478463 -Games 1682 -Branches 16 -Depth 128
```

For Cargo directly, start in `mode_a/sim`.

```sh
cargo run --release --offline --locked --bin rules-fuzz -- --seed 93000000
cargo run --release --offline --locked --bin rules-fuzz -- --help
```

## What happens during a game

1. [Generate a deal](src/fuzz/case.rs) with independent randomness for exploration. Pick from the full legal menu, including physical rune choices.
2. [Explore interactions](src/fuzz/explore.rs) by favoring actions in previously unseen contexts. The key includes the prompt, active and neighboring effects, stack and pending lengths, and a card or action identifier. The runner keeps up to six positions per game by default. It gives extra weight to counters, hidden plays, priority responses, trigger order and replacements. At each saved position it makes a different legal choice and plays up to 48 further decisions including the alternate choice. The main game must finish within 4,000 decisions. Branches may stop at their depth limit.
3. [Check each state](src/fuzz_checks.rs) against the exchanged lists. This includes physical identities, card and rune conservation, remembered deck groups, attachments, face-down cards, turn and combat state, chain references, menu uniqueness and winner conditions. Some checks apply only after cleanup because replacements and pending units can legitimately interrupt it.
4. [Probe selected positions](src/fuzz/check.rs) including every first fork decision, ordering choices and deep stacks. Resampling the hidden cards must preserve the acting player's complete observation and menus. The sampled world must accept the chosen action. After new information appears, the worlds can diverge. A separate clone rejects an illegal action, then replays the legal choice. Both seats' observations and the resulting menus must agree with the original. The compact training menu may omit only physical rune choices.

The interaction count is a search heuristic. It measures distinct keys encountered by this runner and cannot establish rule correctness or code coverage. Its private card labels must stay out of player observations. Short branches do not prove an eventual winner.

## When a check fails

The runner stops on the first detected fault. It saves an original trace before attempting up to 128 reductions. Each deletion must preserve legal play up to the same reported fault. A reduced trace is a diagnostic aid. Keep the original. The replay includes both registration ranks, the deal, starting seat, sideboard swaps, physical action IDs and resampling seeds. The campaign uses feedback from earlier games, so replay the trace instead of starting a new campaign at a failing deal's seed.

The PowerShell wrapper saves traces in `mode_a/sim/target/fuzz-failures`. Direct Cargo runs default to `target/fuzz-failures` relative to the working directory. Use `--out DIR` to change it or `--shrink 0` to disable reduction. Traces are local and ignored under the simulator target directory. Copy important ones before running Cargo clean.

```powershell
$trace = Get-ChildItem .\mode_a\sim\target\fuzz-failures\*-full-*.trace |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
.\mode_a\sim\fuzz.ps1 -Replay $trace.FullName
```

Replay prints each turn, seat, prompt, chain context and action. The native executable exits with 0 on success, 1 for a failed check or decision budget, and 2 for malformed input, a stale action or file error. A decision budget alone is a lead to investigate. Raising `--limit` lets the original campaign run longer. Abort signals and process termination can interrupt recording. Investigate the first unexpected transition, compare the [FAQ](https://www.riftboundfaq.com/) and the [core rules](https://cmsassets.rgpub.io/sanity/files/dsfx7636/news_live/5c7946f7c3b8c6e0faff85ab6dadc6d2e721ea94.pdf), and keep an explicit expected-outcome regression for confirmed bugs.

The [Akshan replay](src/fuzz/fixtures/akshan-porobot.trace) includes the original failing action. Passing the trace checks that Patched Porobot stays in the same location as its attachments when control changes.

The [Call to Glory regression](src/fuzz/tests.rs) replays a saved game up to the point where the old engine offered an unaffordable spell. It checks that the illegal cast is rejected and all remaining options work. The trace alone stops before the rejected action. Run the test as well to check the menu.

```powershell
.\mode_a\sim\fuzz.ps1 -Replay .\mode_a\sim\src\fuzz\fixtures\akshan-porobot.trace
.\mode_a\sim\fuzz.ps1 -Replay .\mode_a\sim\src\fuzz\fixtures\glory-vex.trace
cargo test --offline --locked --manifest-path mode_a/sim/Cargo.toml --bin rules-fuzz glory_under_vex
```

## Tests that know the expected result

The game runner detects contradictions but cannot catch every consistently wrong rule. Two seeded suites calculate outcomes separately on synthetic boards, including combinations outside the registered lists.

- [Chain tests](src/competitive/tests/chain_fuzz.rs) resolve two to nine spells with an independent stack model. They check counter targets by chain ID, caster identity, target loss, prevention, lethal damage, channel state, hand changes and spell destinations. A second scenario checks simultaneous deaths, multiple Guardian Angels, Smite, Sett and Karthus. It verifies XP and which player sees each revealed or drawn card after each trigger.
- [Payment tests](src/competitive/tests/pay_fuzz.rs) enumerate resource allocations for 11 spell, unit, gear and Equip fixtures across four legends. They check affordability, exhaust choices, payment menus and balances. Seed 277 exposed double counting of Dragonsoul Sage when paying Seraphine's cost. The minimized regression also tests both seats with Consult the Past.

Normal Cargo tests include short seeded suites, deliberate state corruption, replay and reduction tests. The existing `check.ps1 -Sweep` adds the extended chain tests and a fixed campaign. To run only the extended cases, use PowerShell from `mode_a/sim` with Cargo on PATH.

```powershell
cargo test --release --offline --locked --lib extended_seeded_chain_oracles -- --ignored
$previous = $env:RIFTLAB_PAY_CASES
try {
    $env:RIFTLAB_PAY_CASES = '100000'
    cargo test --release --offline --locked --lib seeded_payment_oracle
} finally {
    $env:RIFTLAB_PAY_CASES = $previous
}
```

For a failing synthetic case, set `RIFTLAB_CHAIN_SEED` or `RIFTLAB_PAY_SEED` to the printed decimal seed and run `cargo test --release --offline --locked --lib seeded_chain_oracles` or `cargo test --release --offline --locked --lib seeded_payment_oracle`. Leave the corresponding `RIFTLAB_CHAIN_CASES` or `RIFTLAB_PAY_CASES` unset for a single seed. A case count runs consecutive seeds starting at the given seed. Clear the variables afterward to restore the defaults.

To repeat the longer synthetic checks from the [rules audit](RULES_AUDIT.md), open a new PowerShell session in `mode_a/sim` and run the following.

```powershell
$env:RIFTLAB_PAY_SEED = '1798753088463'
$env:RIFTLAB_PAY_CASES = '250000'
$env:RIFTLAB_CHAIN_SEED = '1798753378463'
$env:RIFTLAB_CHAIN_CASES = '75000'
try {
    cargo test --release --offline --locked --lib -- --nocapture seeded_payment_oracle competitive::tests::chain_fuzz::seeded_chain_oracles
} finally {
    Remove-Item Env:RIFTLAB_PAY_SEED, Env:RIFTLAB_PAY_CASES, Env:RIFTLAB_CHAIN_SEED, Env:RIFTLAB_CHAIN_CASES
}
```
