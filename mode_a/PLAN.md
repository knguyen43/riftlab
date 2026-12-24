# Mode A | From Radiance evidence to a Legacy deck

**Decision to make**  
Choose the legal list with the highest expected best-of-three match win rate against the forecast North American paper field. Include legend, chosen champion, 40 cards including that champion, runes, battlefields, sideboard and an explicit boarding policy. Search across all legal options without a card-price constraint. Use tournament information rules. Report draw rates, play versus draw, and sensitivity to a different field. Treat this as a best response to an evolving field. A global optimum or a game-theoretic solution is a stronger claim than any planned experiment supports.

## Calendar and deliverables

| Date in 2027 | Decision |
|---|---|
| By Jan 3 | Freeze the [current paper baseline](README.md), check simulator availability and specify the first test cases. Select baseline decks for human matches while software coverage is incomplete. |
| Jan 4–16 | Track [Legacy previews](https://playriftbound.com/en-us/news/announcements/legacy-preview-season/). Reconcile reveals against the gallery on weekdays. Tag unconfirmed cards and effects. Record which existing interactions change. |
| Jan 8 | Freeze a Minneapolis prediction before seeing registrations. Save both US-only and NA estimates. |
| Jan 9–10 | [Minneapolis Showdown](https://scgcon.starcitygames.com/event/scg-con-minneapolis-2027/) is the first US paper test I could verify. Compare predicted and observed opening fields, then refresh for Miami. |
| Jan 16–17 | [Miami Showdown](https://topdeck.gg/event/miami-riftbound-showdown-series-25000-cash-tournament/) offers another check. Apply the bonus to actual entries. Capacity is 512. |
| Jan 22–28 | Use Pre-Rift for rules examples. Sealed deck popularity gets zero weight in a constructed forecast. |
| Jan 29 | [Legacy launches](https://playriftbound.com/en-us/news/announcements/august-2026-roadmap/). Freeze the legal pool and rules version for the first tests. Start a separate field model. |
| Feb 5–7 | Compare the initial model against Madrid. Keep this international signal in a separate scenario to measure how adoption could shift US play. |
| Feb 9 | Internal target for a primary deck, alternative, boarding guide, play/draw plans, unresolved risks and test evidence. Move earlier if deck submission requires it. |
| Feb 12–14 | [Philadelphia Regional](https://playriftbound.com/en-us/news/organizedplay/riftbound-2027-premier-play/) is the first listed US Legacy Regional. Friday requires 5–2 or better over seven rounds. Track advancement alongside expected wins. |
| Mar 12 and Mar 26–28 | Check the [pre-Continental ban window](https://playriftbound.com/en-us/news/announcements/radiance-ban-list-updates-effective-november-23-2026/), then validate again for [Dallas](https://playriftbound.com/en-us/news/announcements/august-2026-roadmap/). |

Philadelphia is 14 days after launch. A shortlist with explicit limits is credible. A thoroughly validated all-card engine and strong generalist from scratch by that date are uncertain. If unsupported cards or unconvincing play remain, use paper testing for those matchups and label the coverage gap. Keep the event research useful even if the software slips.

## What changes because of the conversation

The supplied conversation gives leads to investigate. The performance numbers are self-reports from other games, with different engines, budgets and objectives.

1. **Check Greg's engine first.** He reports implementing the Riftbound card pool, training exact matchups and lacking a calibrated strength estimate. Ask whether his simulator is available for local research and covers sideboarding, hidden information, current FAQ rulings and Legacy. Request a small set of deterministic test traces if access is unavailable. His [public MTG implementation](https://github.com/greggg230/mtg-zero) is architecture background. No access to private code is assumed.
2. **Test a cheap policy before paying for deep search.** Gonçalo reported beating heuristics around 150k games in Pauper, better play around a million, and roughly 16k decisions per second in a search-free run. None is a speed or quality target for RiftLab. The 150M-game distributed example also suggests keeping the first learner and batched inference on one machine.
3. **Learn beliefs about hidden cards.** Both developers highlighted hand prediction. Greg also predicts deck contents. Feed the policy public zones, own information and a compact history of reveals, actions, spent resources and sideboard clues. When lists are public, condition on known cards directly. Predict hidden changes after sideboarding. Compare a summary against no history before adding full attention over the log.
4. **Generalization requires testing.** Training on thousands of cards across known decklists does not demonstrate discovery of optimal new lists. Train the pilot on many builds and deliberately withhold entire variants to measure whether a newly generated deck receives competent play.

The old RiftLab [paired experiment](D:/RiftLab/runs/experiments/search-budget-ab-2026-12-18/report.json) is a useful guardrail. Under shared load, the adaptive arm used 9,783 seconds of self-play versus 12,968 for uniform search across 1,024 games each, a 24.6% reduction. It then went 104–152 under equal evaluation budgets. That result concerns adaptive 16/32 versus uniform 32 in one Irelia mirror. It does not settle direct policy training for Legacy.

## Experiment order

### 1. Make the result trustworthy

- Separate a versioned rules environment from the Python learner and deck optimizer. Expose legal actions, public observation per seat, random seed, step, terminal scoring, replay and state cloning. If a new runtime is required, benchmark native CPU simulation with batched PyTorch inference before adding multiple GPUs.
- Track card identifiers, printed and effective text, errata date and format. Use [Riot's rules and ban list](https://playriftbound.com/en-us/rules-hub/) and prioritize [Riftbound FAQ](https://www.riftboundfaq.com/) for specific interactions per the project's earlier convention. Flag conflicts for event adjudication. Riot has [announced Legacy templating and rules changes](https://playriftbound.com/en-us/news/organizedplay/testing-start-of-game-rules/). Experimental second-player rules should stay disabled until confirmed.
- Test priority, simultaneous triggers, hidden cards, combat, scoring, replacement effects, target legality, rune and power payment, choosing battlefields, the next game's initiative, and [sideboarding including champion swaps](https://www.zero.gg/riftbound/rules/tournament/competition-formats). Reject unsupported cards explicitly. Annotate every recommendation with the share of opponents fully covered. Never award a win for an engine exception.
- Require deterministic replay and a hidden-information test. Swap two unseen opponent cards while preserving all observations. The actor's inputs, action mask and fixed-seed policy must be identical. Ground-truth hidden cards may supervise a training loss only. Evaluate belief calibration against a baseline using just unseen deck frequencies.

### 2. Train one pilot across varied decks

Start with the [Vegas lists](starting_lists.json), alternative builds and a mix of weaker and stronger opponents. Sample broadly during learning, including unpopular strategies. Score the final candidates with the forecast weights. A pilot trained exclusively on the five most popular lists would miss over 70% of the current modeled entries.

- Compare a small masked [PPO actor-critic](https://arxiv.org/abs/1707.06347) using real match rewards against a modest search teacher on identical hardware and elapsed time. Do not train a new policy merely to imitate its own random actions. Skip search when only one action is legal. Preserve discounting and player perspective across passes and reactions.
- Estimate win probability, action probabilities and card beliefs from the acting player's view. When searching, sample legal hidden worlds without replacement, constrained by known zones, remaining copies and hand size. A separate head for each possible card alone does not enforce these constraints. Check for hidden-information leakage at opponent nodes. [Research on imperfect-information search](https://arxiv.org/abs/2007.13544) motivates testing belief-aware search.
- Freeze pilots for comparisons. Hold out variants, include heuristic and earlier model opponents, alternate seats using paired seeds and compare play against human judgments in tactical positions. Log useful decisions per second, completed matches per dollar and strength at equal time. Promote changes only on fresh comparisons. A pilot that misplays a combo can make a good list look bad.

### 3. Search decks and verify every finalist

1. Seed diverse legal lists. Explore one-card swaps, multi-card packages, rune ratios, battlefields, champions, sideboarding policies and entirely new shells. Keep every strategy eligible. The initial list pool sets an exploration order.
2. Preserve multiple strategies by tracking candidates in separate groups for legend, resource curve and tactical plan. Use a cheap model to propose trials after real outcomes accumulate. [Surrogate-assisted MAP-Elites for Hearthstone](https://digitalcommons.njit.edu/fac_pubs/2802/) is a relevant precedent. Its results do not establish gains here.
3. Screen against identical opponent variants and seat pairs. Drop clear losers early. Spend extra games on uncertain and common pairings. Recheck with stronger pilots and fresh seeds. Hold out a final test set from all deck selection. Compare each swap against its parent under the same conditions.
4. For candidate d, sum each opponent's predicted share times the estimated probability of winning a best-of-three match against it. Simulate boarding and game order directly. Resample whole paired matches and vary event weights separately. Disclose missing coverage, the uncertainty interval for the paired difference and any rank reversal. Keep a robust alternative when the result depends on one forecast.
5. Separate early-round and winning-table scenarios if there is enough evidence. For Legacy, create distinct scenarios for returning decks, successful preview builds, and newly discovered counters. Test a range of adoption rates. Update with real paper entries as they arrive. Never silently carry a Radiance share, Elo rating or matchup result into a fresh set.

## Compute options

Prices checked December 22, 2026, in USD. Hourly quotes can change with availability. Day costs assume 24 billed hours and omit extra storage, transfer, taxes and idle resources.

| Option | Cost | Recommended use |
|---|---:|---|
| Current PC | Existing hardware | CPU simulation, field analysis, unit tests and a matched throughput baseline. |
| [Google AI Plus](https://gemini.google/us/subscriptions/?hl=en) | $4.99/month, 50 Colab units | Interactive experiments with a custom Python learner. No general Google Cloud credit in this tier. |
| [Google AI Pro](https://gemini.google/us/subscriptions/?hl=en) | $19.99/month, 200 Colab units | More notebook capacity. Check trial terms before budgeting. |
| [SFSU POLARIS](https://athelp.sfsu.edu/hc/en-us/articles/31635404607763-High-Performance-Computing-HPC-Overview) | Faculty-sponsored access, allocation unconfirmed | Request a modest one-node study first. GPU nodes list four 80 GB A100s each. CPU resources may matter more for simulation. |
| [Runpod A5000](https://www.runpod.io/gpu-models) | $0.27/hour, $6.48/day | 24 GB VRAM, listing shows 9 vCPUs. Cheap comparison point. |
| [Runpod RTX 3090](https://www.runpod.io/gpu-models) | $0.50/hour, $12/day | 24 GB VRAM, listing shows 16 vCPUs. First rental choice if the simulator needs more CPU. |
| [Lambda A6000](https://lambda.ai/instances) | $1.09/hour, $26.16/day | 48 GB VRAM, 14 vCPUs. Consider if a measured run needs more VRAM. |

Google's paid Plus benefit applies to Colab. [Colab's FAQ](https://research.google.com/colaboratory/faq.html) explains variable GPU supply, idle timeouts, a typical maximum of 12 hours per notebook and exclusion of promotional or extended free trials from premium Colab. Check the actual unit balance before relying on any [student offer](https://blog.google/innovation-and-ai/products/gemini-app/student-offer-google-ai/). Colab units do not represent hours. Use periodic checkpoints in durable storage, including optimizers, seeds, rules version and replay position. Avoid relying on an open notebook for an unattended long run.

### First paid experiment

Do this only after a simulator and pilot can run the same workload locally and on Linux. Run a fixed batch locally, on paid Plus if available, and on one rented host. Measure completed games over an end-to-end interval including actor inference, updates, validation and checkpointing. Record GPU model, CPU count, memory use, actor idle time, inference batch size and restart success. Compare actual strengths at the same cost. An A5000 must sustain 54% of the 3090's throughput to tie on games per dollar at these prices.

For Colab, note the balance before and after a timed run. Use units consumed. If the display rounds too aggressively, extend the experiment until a measurable change appears. For rentals, use the actual price of the benchmarked host. The examples use invented inputs solely to demonstrate the calculator.

```powershell
python mode_a/budget.py --minutes 30 --games 1000 --units 5
python mode_a/budget.py --minutes 30 --games 1000 --hourly 0.50
```

A two-hour pilot on each Runpod configuration at the listed rates costs $1.54 in compute before extras. Stop and release rented instances after collecting results. Do not commit to a month or a multi-GPU job yet.

For a [POLARIS request](https://athelp.sfsu.edu/hc/en-us/articles/33475396270099-Frequently-Asked-Questions-FAQ), propose a reproducible comparison of reinforcement learning and search for decision-making with hidden information. An initial estimate is one GPU, 16 CPU cores, 64 GB memory, 50 GB scratch and two hours. Include a CPU-only comparison, then ask for a larger allocation only if the measured results justify it. Confirm the intended research is eligible with the faculty sponsor.
