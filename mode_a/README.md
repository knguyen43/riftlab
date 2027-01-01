# Mode A | North American paper tournament research

**Research snapshot · December 22, 2026**  
**Primary target · Legacy in Philadelphia, February 12–14, 2027**  
**First forecast test · Radiance in Minneapolis, January 9–10**

Start by testing **Rek'Sai and Fiora**. Use **Sett and Irelia** as comparators. Include **Kai'Sa and Lillia** as specific checks on Rek'Sai. The evidence below concerns human results at the legend level. A win attributed to a legend cannot be attributed to its highest-placing 40 cards.

This directory is independent of the Irelia trainer. It contains reproducible field forecasts, Swiss matchup counts, competitive starting lists and a compute estimator. The [generalist PPO pilot](PPO.md) trains on all 29 registrations. Its evaluation panel measures learning progress and does not establish deck rankings. [Experiment design and rental plan](PLAN.md) covers the next phase.

## What the paper results suggest

Rek'Sai recorded **414 wins and 310 losses** in decisive nonmirror Swiss matches with both legends identified. It had a positive record at all four measured events. The Championship record was 68–37, Rebound 157–128, Challenge 133–103 and Mexico City 56–42. Riot also reports [10 of 11 reaching Day 2 and Kennen winning the championship](https://playriftbound.com/en-us/news/announcements/best-ofs-for-the-north-american-championship/).

| Opponent | Rek'Sai W–L | Decisive share won | First question to test |
|---|---:|---:|---|
| Fiora | 42–22 | 65.6% | Does the edge survive optimized sideboarding? |
| Irelia | 42–24 | 63.6% | Can Irelia reduce the deficit on the draw? |
| Nasus | 40–37 | 51.9% | How much does the result depend on which list is played? |
| Kai'Sa | 17–36 | 32.1% | Which main or sideboard substitutions most improve this matchup? |
| Lillia | 11–23 | 32.4% | Can the same substitutions address both weaknesses? |

The matchup data suggest testing the third-place **Rek'Sai, Breacher** list from Vegas first. Record the cost of every change against the rest of the field. At the estimated NA shares, improving Kai'Sa and Lillia by 10 percentage points each is worth about one percentage point overall. Giving back just over one point across the other 90% of opponents could erase that gain. This is a trade-off calculation, not an observed effect.

The uncertainty is material. In the [leave-one-out comparisons](sensitivity.csv), Fiora takes first when the championship is removed. Removing the whole Vegas weekend leaves Mexico City as the only source of matchups and brings Kennen, Nasus and Lillia to the front. Preserve multiple candidates. [Mexico City](https://riftseeker.lol/news/2026-12-21-mexico-city-showdown-nasus-wins/) was won by Nasus against Irelia, with no complete lists on that event page.

## Field construction

I used in-person 1v1 constructed events after the [November 23 ban](https://playriftbound.com/en-us/news/announcements/radiance-ban-list-updates-effective-november-23-2026/). This sample contains US and Mexican events. I found no comparable Canadian post-ban field to add. The US-only view is important for Minneapolis. International and online data can propose strategies separately. They get zero weight here.

| Start | Field | Entries | Unidentified | NA weight |
|---|---|---:|---:|---:|
| Dec 11 | [Las Vegas championship](https://playriftbound.com/en-US/events/117670866933751199) | 373 | 0 | 11.93% |
| Dec 12 | [Las Vegas Rebound](https://playriftbound.com/en-US/events/117671264015132275) | 703 | 1 | 15.23% |
| Dec 13 | [Las Vegas Challenge](https://playriftbound.com/en-US/events/117671426764746284) | 761 | 62 | 16.38% |
| Dec 12 | [Baltimore](https://riftbound.org/meta/tournaments/riftbound-10000-cash-tournament-at-pro-play-summit-baltimore-2026-12-12) | 64 | 9 | 8.85% |
| Dec 19 | [Mexico City Showdown](https://playriftbound.com/en-US/events/117788298181288950) | 519 | 50 | 47.61% |

The sample has **2,420 entries, 2,298 known legends and 52 distinct legend identities**. Entrants can appear at multiple events. Each Riot event uses the set of teams in its first-round standings joined to the public legend field. The [Rebound](https://www.zero.gg/riftbound/events/456446014731589/meta) and [Challenge](https://www.zero.gg/riftbound/events/461732731211959/meta) headers show 918 and 989, respectively. The standings supply the lower denominators above. Riot's recap table lists 362 named championship entries in its rows. The public roster joined to the opening standings resolves all 373, including 52 Nasus. Baltimore uses the 64 rows of the linked standings. Its field informs demand only.

The weighting rule is a starting assumption. Each event receives a score equal to the square root of entries, multiplied by 1.5 at 500+ entries, multiplied by 0.6 for a side event, and halved every 21 days. Divide by the square root of the number of events sampled from that convention, then normalize all scores to 100%. [Riot's schedule](https://teamfighttactics.leagueoflegends.com/en-gb/news/esports/convergence-fest-side-events-and-the-encore-details/) shows why overlapping Vegas participation is plausible. This discount reduces dependence without assuming exact deduplication.

| Legend | NA estimate | US-only estimate |
|---|---:|---:|
| Nasus | 6.66% | 9.56% |
| Vex | 6.60% | 7.70% |
| Irelia | 5.48% | 8.01% |
| Lillia | 5.12% | 5.39% |
| Fiora | 5.00% | 7.26% |
| Kai'Sa | 4.90% | 6.37% |
| Kennen | 4.85% | 4.36% |
| Diana | 4.54% | 4.46% |
| Rek'Sai | 4.39% | 5.93% |
| Unidentified | 7.19% | 4.96% |

The leading five named legends cover only **28.9%** of the NA field. A five-deck training league would miss most of it. Unknown entries stay visible. Split each legend into observed build variants when more lists are available. Keep unknown-list uncertainty separate from off-meta legends with known identities. [Full field](field.csv) includes 500+ only, no sides, no size bonus, and seven-day half-life variants. All share columns are fractions. The remaining columns are observed counts.

## How to interpret the scores

Of 6,941 first-stage Swiss match records, **6,092** had an explicit winner and loser, two identified distinct legends, and both teams in the opening field. Excluded records include byes, draws, missing labels, mirrors and anomalous records. Top cuts are excluded. A recorded win may include a concession. The [matchup table](matchups.csv) counts each result once. The [screen](screen.csv) estimates which candidates deserve simulation time.

For each pairing add 10 hypothetical wins and 10 hypothetical losses, then multiply the resulting win fraction by the opponent's field share and sum. Unobserved matchups, mirrors and unknowns contribute 50%. This dampens small samples. The screen uses pooled results and weights the **opponent mix** by event. Its US-field column changes only the opponent mix. To exclude foreign match results too, see the Mexico City omission in the sensitivity file. Columns with 10 and 40 vary the total number of hypothetical outcomes.

The screening score confounds pilot skill, Swiss pairings, repeated competitors, deck variants and draw behavior. It is not a calibrated prediction. Do not use a small gap between scores to justify a card swap. With only three geographic clusters, a confident regional ranking is premature.

## Starting lists and data quality

The [original tables](data/vegas_lists.json) contain 29 unique placements across 28 legends from [Riot's Best-Ofs](https://playriftbound.com/en-us/news/announcements/best-ofs-for-the-north-american-championship/). Repeated appearances of the same list at the same placement count once. The [experimental lists](starting_lists.json) include the chosen champion, 39 remaining main cards, sideboard, runes and battlefields. These are starting points selected for performance. Their frequency tells us nothing about field representation.

The published seventh-place Vex table totals 41 cards including its chosen champion. [Mobalytics](https://mobalytics.gg/riftbound/decks/vex-gloomist-na-regional-championship-top-8-bsweitz) and [Riftools](https://www.riftools.app/decklists/riftbound-regional-championship-north-america-2026/7-bsweitz-vex-gloomist) list one additional Vex, Apathetic. Only the labeled test variant uses that count. The exact original registration remains unconfirmed.

The checker enforces sizes, three distinct battlefields, a standard three-copy cap across chosen champion, main and sideboard, and exact normalized names from the [Riot 1v1 ban list](https://playriftbound.com/en-us/rules-hub/). It does not validate all card identities, errata, domains, signature restrictions, alternate names or event exceptions. Require a full versioned legality check before entering an event. The legend code dictionary uses the existing local Riot gallery snapshot. The two Master Yi legends stay separate.

## Reproduce locally

From the RiftLab directory, Python 3.10 or newer is sufficient. These commands read the bundled data and run offline.

```powershell
python mode_a/forecast.py
python mode_a/decks.py
python -B -m unittest discover -s mode_a -v
```

Optional online refresh uses `./mode_a/refresh.ps1` to rebuild the four Riot aggregates and the published deck tables. It overwrites the corresponding snapshot files. No player names or identifiers are written to the research dataset. Review changes before updating the regression totals. Baltimore was counted separately. The full scope, dates and source URLs are in [events.json](data/events.json). Freeze this snapshot before adding new events. For another format, create a separate event set and update the dates, rules and legend mappings.
