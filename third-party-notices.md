# Third-party code

The training backend imports `zero.mcts` and `zero.net` from [Gregg Keithley's zero-core](https://github.com/greggg230/zero-core), pinned to commit `9538e15d1b1239e5ea49570b23e39713dcbd4363`.

The repository is MIT licensed. A copy is included at [licenses/zero-core-MIT.txt](licenses/zero-core-MIT.txt). Its original LICENSE stays with the checkout in `third_party/zero-core/LICENSE`. Run `python scripts/bootstrap_zero.py` to fetch the exact revision. The upstream source is imported without modifications. No code from the unlicensed AlphaRune simulator is included.

The Riftbound environment, actions, observations, card effects, runner adapter and tests in `riftbound_zero/` are original project code. Card text and imagery are owned by Riot Games; official sources and inspected metadata corrections are recorded in `research/verified-card-effects.json`.
