"""Validate checkpoint_field output and report deck scores with paired uncertainty."""
import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

from .checkpoint_field import CHECKPOINTS, schedule

HERE = Path(__file__).parent


def ranks(x):
    # Descending midranks, including ties in the balanced scores.
    v = np.round(x, 10)
    return 1 + (v[None, :] > v[:, None]).sum(1) + ((v[None, :] == v[:, None]).sum(1)-1)/2


def read_panel(path, k, r, ids):
    with path.open() as stream:
        rows = [tuple(map(int, row)) for row in list(csv.reader(stream))[1:]]
    plan = schedule(ids, r)
    expected = [(k, r, *spec, seat) for spec in plan for seat in ([-1] if k else [0, 1])]
    if [(*row[:-2], row[-1]) for row in rows] != expected or any(
            row[-2] not in (0, 1) for row in rows):
        raise ValueError(f"Unpaired, incomplete or invalid game data in {path}")
    return rows


def weights(ids):
    with (HERE/"sim/registrations.tsv").open(encoding="utf8") as f:
        names = {int(i): name if name.startswith("Master Yi,") else name.split(",")[0]
                 for i, zone, name, _ in csv.reader(f, delimiter="\t") if zone == "Legend"}
    with (HERE/"field.csv").open(encoding="utf8") as f:
        field = {r["legend"]: float(r["na"]) for r in csv.DictReader(f)}
    if sorted(names) != ids:
        raise ValueError("Wrong deck pool")
    count = Counter(names.values())
    mass = np.array([field[names[i]]/count[names[i]] for i in ids])
    return [names[i].split(",")[0] for i in ids], mass


def collect(root):
    config = json.loads((root/"manifest.json").read_text())
    ids, repeats = config['config']['ranks'], config['pairs']
    names, mass = weights(ids)
    n = len(ids)
    idx = {d: j for j, d in enumerate(ids)}
    # Collapse opposite starts on each seed. Exact list mirrors are symmetric.
    rates = np.full((len(CHECKPOINTS), n, n, repeats), .5)
    starters = np.zeros(len(CHECKPOINTS))
    for t, k in enumerate(CHECKPOINTS):
        for r in range(repeats):
            for _, _, seed, first, a, b, winner, _ in read_panel(root/f"{k}-{r}.csv", k, r, ids):
                shift = .25 if winner == 0 else -.25
                rates[t, idx[a], idx[b], r] += shift
                rates[t, idx[b], idx[a], r] -= shift
                starters[t] += first == winner
    control = read_panel(root/"0-0.csv", 0, 0, ids)
    # Cluster both starters and both pilot assignments for a given deal.
    clusters = {}
    for _, _, seed, first, a, b, winner, seat in control:
        clusters[seed] = clusters.get(seed, 0) + (winner == seat)/4
    return ids, names, mass, rates, np.array(list(clusters.values())), starters/(n*(n-1)*repeats)


def summarize(x, w):
    # x[deck,opponent,seed]. Independent deals within matchup. Preserve
    # the same seed across starts and checkpoints before computing variance.
    score = (x.mean(-1)*w).sum(1)
    se = np.sqrt((x.var(-1, ddof=1)*w**2).sum(1)/x.shape[-1])
    return score, se


def holm(delta, error):
    z = np.divide(np.abs(delta), error, out=np.zeros_like(delta), where=error > 0)
    p = np.array([math.erfc(t / math.sqrt(2)) for t in z])
    order = p.argsort()
    adjusted = np.empty_like(p)
    adjusted[order] = np.minimum(1, np.maximum.accumulate(p[order]*np.arange(len(p), 0, -1)))
    return adjusted


def report(root, out):
    ids, names, mass, rates, control, starters = collect(root)
    out.mkdir(parents=True, exist_ok=True)
    n = len(ids)
    balanced = (1-np.eye(n))/(n-1)
    early, late = rates[:3].mean(0), rates[-3:].mean(0)
    windows = list(zip([f"{k//1000}k" for k in CHECKPOINTS], rates))
    windows += [('early', early), ('late', late)]
    rows = []
    info = dict(games=int(rates.shape[0]*n*(n-1)*rates.shape[-1]),
                panel_mass=float(mass.sum()), control_games=len(control)*4,
                control_wins=int(control.sum()*4), control_rate=float(control.mean()),
                control_margin=float(1.96*control.std(ddof=1)/np.sqrt(len(control))),
                starter_rates=starters.tolist())
    for label, w in [('equal', balanced), ('na', mass/mass.sum())]:
        scores = {s: summarize(x, w) for s, x in windows}
        positions = {s: ranks(v) for s,(v,_) in scores.items()}
        delta, error = summarize(late-early, w)
        adjusted = holm(delta, error)
        info[label] = dict(correlation=float(np.corrcoef(positions['early'], positions['late'])[0, 1]),
                           endpoints=float(np.corrcoef(positions['10k'], positions['100k'])[0, 1]))
        for i, deck in enumerate(ids):
            row = dict(panel=label, registration=deck, legend=names[i])
            for s,(v,se) in scores.items():
                row[s] = round(v[i]*100, 3)
                row[s+'_rank'] = float(positions[s][i])
                row[s+'_margin'] = round(196*se[i], 3)
            row.update(change=round(100*delta[i], 3), change_margin=round(196*error[i], 3),
                       holm_p=float(f"{adjusted[i]:.6g}"))
            rows.append(row)
    with (out/'rankings.csv').open('w', newline='', encoding='utf8') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    (out/'summary.json').write_text(json.dumps(info, indent=2)+'\n')
    print(info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    report(args.root, args.out)
