# Radiance pilot rankings across ten checkpoints

[Download the sortable heatmap](rankings.html) and open it locally, or browse [all 29 lists and ten checkpoints](rankings.csv) and the [panel statistics](summary.json).

Rumble #338 and Evelynn #145 placed first and second respectively over the 80k, 90k and 100k checkpoints under both weighting schemes. Kai'Sa #69 placed third. The biggest change was Nasus #6, which started last at 10k, reached ninth in the late window and finished fifteenth at 100k in the North American projection. Its advantage varied even among late checkpoints.

## What was measured

All ten frozen checkpoints from radiance-ppo-001 used the pilot's original simulator binary (SHA-256 `32de55dc30af1509a489a9b195d6d69c8b8fd5f0c3a922b84cbf8fcad5c15a04`). It predates the later token-history and Vex discount corrections. The results measure the original pilot. Re-evaluate under corrected rules before choosing a tournament list.

- Each checkpoint piloted both sides of 406 distinct pairings. Four fresh seeds per matchup were reused across checkpoints. Each seed played both starters, with physical seats reversed on alternating rounds. Each list played 224 games per checkpoint. All 32,480 games completed. Starting players won 55.1%.
- A separate control reused the first seed block, swapping which model played each deck on each deal. The 100k policy beat the 10k policy 1,338 to 286. The approximate 95% interval is 80.5% to 84.3%, clustering the four games per seed. The control games do not contribute to rankings.
- Policies sampled legal choices without search. Both pilots changed together in the ranking games. A rising win rate could reflect better piloting of a deck, a change in how the opponents play, or both. Intermediate checkpoints need not improve monotonically.
- Early and late windows average 10–30k and 80–100k respectively. The North American rank correlation was 0.79 between windows and 0.62 between 10k and 100k. Equal-opponent correlations were 0.76 and 0.60.

## Reading the scores

The primary panel uses the [North American forecast](../../field.csv), normalized over 79.61% of forecast mass. Kennen's weight is split between lists #1 and #5. Master Yi uses the Wuju Bladesman entry. Exact same-list matches contribute 50% by symmetry. The equal panel weights the other 28 registrations uniformly. Checkpoint columns are percentages, ranks use midranks for ties, and change is late minus early in percentage points.

For each matchup the analysis averages the two starts on each seed, then computes early and late means and their difference on that same seed. It estimates the variance of each matchup mean across the four seeds and sums variances with squared opponent weights. Margins are 1.96 standard errors. The holm_p column adjusts two-sided normal approximations across the 29 changes per panel. In the primary panel, Nasus, Viktor and Lux rose, while Rek'Sai, Vex, Draven, Ornn, Irelia and Master Yi fell at the 5% adjusted threshold. These tests concern changes in score, not differences between adjacent ranks. Estimates are exploratory given the small number of deals per matchup, one training trajectory, fixed lists, game-one play and uncertainty in the field forecast.

## Reproduce locally

Use the [PPO setup](../../PPO.md) with the archived pilot library and trusted local checkpoint directory. The runner checks the library hash against the saved training configuration. Raw game logs and weights stay local. The runner resumes completed CSV blocks, so use a new output directory for another experiment.

```powershell
python -B -m mode_a.checkpoint_field --run $run --out runs/field-pilot --workers 10 --pairs 4
python -B -m mode_a.field_report runs/field-pilot mode_a/results/pilot-001
python -B -m mode_a.field_view mode_a/results/pilot-001
```
