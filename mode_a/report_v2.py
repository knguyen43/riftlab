"""Compare fixed-duration trials. Intervals condition on trained models, not training luck."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

DEALS = 812
BLOCK = 32
EXPLORATORY = ("v1", "compact", "cards", "adapters", "compact_cards", "v2")
PAIRED = ("v1", "compact_cards")


def load(path):
    return json.loads(path.read_text())


def compare(root, seeds, out):
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("Provide distinct trial seeds")
    rng = np.random.default_rng(250710)
    timings, panels, groups = [], [], []
    configs = []
    draws = 10000
    for seed in seeds:
        directory = root/str(seed)
        config = load(directory/"config.json")
        if config.pop("seed") != seed or (configs and config != configs[0]):
            raise ValueError("Incompatible trials")
        configs.append(config)
        arms = tuple(config.get("arms", EXPLORATORY))
        if arms not in (EXPLORATORY, PAIRED):
            raise ValueError("Unknown trial design")
        ladder = PAIRED if arms == PAIRED else ("v1", "compact", "compact_cards", "v2")
        for arm in arms:
            trained = load(directory/arm/"train.json")
            if ((trained["seed"], trained["arm"]) != (seed, arm)
                    or not np.isfinite(trained["seconds"])
                    or trained["seconds"] < config["budget"]
                    or (timings and trained["source"] != timings[0]["source"])):
                raise ValueError("Wrong model metadata")
            timings.append(trained)
        opponents = [("start", arms), ("v1", arms[1:])]
        opponents.extend((a, (b,)) for a, b in zip(ladder[1:], ladder[2:]))
        for opponent, names in opponents:
            # Both assignments on a deal stay together. Each batch draws
            # from one RNG, so resample whole batches, preserving paired
            # columns between arms. Last batch can have fewer than 32 deals.
            pairs = []
            for arm in names:
                doc = load(directory/arm/f"vs-{opponent}.json")
                scores = doc["pairs"]
                if ((doc["seed"], doc["arm"], doc["rival"]) != (seed, arm, opponent)
                        or len(scores) != DEALS or set(scores) - {0, 1, 2}
                        or sum(scores) != doc["wins"] or doc["games"] != 2*DEALS):
                    raise ValueError(f"Invalid pairs for {arm}, {seed}")
                pairs.append(scores)
            matrix = np.array(pairs).T / 2
            cuts = np.arange(0, len(matrix), BLOCK)
            sums = np.add.reduceat(matrix, cuts, axis=0)
            sizes = np.diff(np.r_[cuts, len(matrix)])
            for first, count, totals in zip(cuts, sizes, sums):
                wins = dict.fromkeys(arms, "")
                wins.update(zip(names, (2*totals).astype(int)))
                groups.append(dict(seed=seed, rival=opponent, first_deal=first, games=2*count, **wins))
            picks = rng.integers(len(cuts), size=(draws, len(cuts)))
            boot = sums[picks].sum(axis=1)/sizes[picks].sum(axis=1)[:, None]
            panels.append((seed, opponent, np.vstack([matrix.mean(0), boot])*100))
    out.mkdir(exist_ok=True, parents=True)

    def scores(label):
        return np.stack([values for _, rival, values in panels if rival == label])

    def interval(name, values):
        pooled = values.mean(0)
        lo, hi = np.percentile(pooled[1:], [2.5, 97.5])
        return {name: round(pooled[0], 3), name+"_lo": round(lo, 3), name+"_hi": round(hi, 3)}

    def times(arm):
        return np.array([r["seconds"] for r in timings if r["arm"] == arm])

    anchor, duel = scores("start"), scores("v1")
    v1_rate = (anchor[:, :, 0] - 50)*3600/times("v1")[:, None]
    summary, rates = [], {}
    for i, arm in enumerate(arms):
        trials = [r for r in timings if r["arm"] == arm]
        elapsed = times(arm)
        games = sum(r["games"] for r in trials)
        decisions = sum(r["decisions"] for r in trials)
        rate = (anchor[:, :, i] - 50)*3600/elapsed[:, None]
        rates[arm] = rate
        row = dict(arm=arm, params=trials[0]["params"], inputs=trials[0]["width"],
                   games=games, decisions=decisions, train_s=round(sum(elapsed), 2),
                   games_h=round(3600*games/sum(elapsed)), decisions_s=round(decisions/sum(elapsed), 1))
        row.update(interval("vs_source_pct", anchor[:, :, i]))
        row.update(interval("gain_pp_h", rate))
        row.update(interval("net_vs_v1_pp_h", rate-v1_rate))
        if i:
            row.update(interval("vs_trained_v1_pct", duel[:, :, i-1]))
        summary.append(row)
        print(arm, row['games_h'], row['vs_source_pct'], row['net_vs_v1_pp_h'],
              row.get("vs_trained_v1_pct"))
        for j, trial in enumerate(trials):
            trial["vs_source_wins"] = round(anchor[j, 0, i]*(2*DEALS)/100)
            trial["vs_trained_v1_wins"] = round(duel[j, 0, i-1]*(2*DEALS)/100) if i else ""
    increments = []
    for base, arm in zip(ladder, ladder[1:]):
        a, b = arms.index(arm), arms.index(base)
        row = dict(base=base, arm=arm)
        row.update(interval("source_delta_pp", anchor[:, :, a] - anchor[:, :, b]))
        row.update(interval("rate_delta_pp_h", rates[arm] - rates[base]))
        direct = scores(base)[:, :, 0]
        row.update(interval("direct_pct", direct))
        for j, seed in enumerate(seeds):
            row[f"wins_{seed}"] = round(direct[j, 0]*(2*DEALS)/100)
        increments.append(row)
    outputs = [("metrics", summary), ("trials", timings), ("increments", increments),
               ("blocks", groups)]
    if arms == PAIRED:
        by_seed = []
        for j, seed in enumerate(seeds):
            row = {"seed": seed}
            for arm in arms:
                row[arm+"_pp_h"] = round(rates[arm][j, 0], 3)
            delta = rates["compact_cards"] - v1_rate
            row.update(interval("net_vs_v1_pp_h", delta[j:j+1]))
            row.update(interval("direct_pct", duel[j:j+1, :, 0]))
            by_seed.append(row)
        outputs.append(("paired", by_seed))
    for name, rows in outputs:
        with (out/f"{name}.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[-1]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    (out/"settings.json").write_text(json.dumps(dict(configs[0], seeds=seeds), indent=2)+"\n")
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("seeds", type=int, nargs="+")
    args = p.parse_args()
    compare(args.root, args.seeds, args.out)
