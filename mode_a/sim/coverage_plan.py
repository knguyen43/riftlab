"""Prioritize registration coverage with the pinned NA paper forecast.

No gameplay or win-rate inference. No network, ML runtime, or card text needed.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import io
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
COLUMNS = ("na", "us", "large_only")
CAPS = (0, 6, 16, 19, 27, 37, 49, 64, 80, 100)
SCALE = 200_000_000  # field.csv has eight decimals and at most two variants per legend


@dataclass(frozen=True)
class Deck:
    place: int
    legend: str
    names: frozenset[str]
    gaps: frozenset[str]
    mass: tuple[int, int, int]


@dataclass(frozen=True)
class Plan:
    places: tuple[int, ...]
    count: int
    mass: tuple[int, int, int]


def read():
    def rows(path, delimiter=","):
        with path.open(encoding="utf-8-sig", newline="") as src:
            return list(csv.reader(src, delimiter=delimiter))

    raw = rows(ROOT.parent / "field.csv")
    weights = {r[0]: tuple(Decimal(r[raw[0].index(c)]) for c in COLUMNS) for r in raw[1:]}
    if len(weights) != len(raw)-1 or any(abs(sum(v[i] for v in weights.values())-1) > Decimal(".00001")
                                       for i in range(3)):
        raise ValueError("Malformed forecast")
    data = (ROOT / "src/data.rs").read_text(encoding="utf8")
    native = set(re.findall(r'\bname:\s*"([^"]+)"', data))
    members, labels = defaultdict(set), {}
    for place, section, name, qty in rows(ROOT / "registrations.tsv", "\t"):
        p = int(place)
        if int(qty) <= 0:
            raise ValueError(f"Bad count for placement {p}")
        members[p].add(name)
        if section == "Legend":
            labels[p] = name if name in weights else name.split(",", 1)[0]
            if labels[p] not in weights:
                raise ValueError(f"No forecast for {name}")
    variants = Counter(labels.values())
    check = {int(r[0]): set(filter(None, r[4].split(" | "))) for r in rows(ROOT / "coverage.csv")[1:]}
    if set(members) != set(labels) or set(members) != set(check):
        raise ValueError("Registration, legend or coverage mismatch")
    result = []
    for p, names in sorted(members.items()):
        label = labels[p]
        gaps = names - native
        if gaps != check[p]:
            raise ValueError(f"Stale coverage for placement {p}. Rebuild coverage.csv.")
        mass = tuple(w * SCALE / variants[label] for w in weights[label])
        if any(m != int(m) for m in mass):
            raise ValueError("Increase integer precision for this forecast")
        result.append(Deck(p, label, frozenset(names), frozenset(gaps), tuple(map(int, mass))))
    return result


def frontier(decks, caps=CAPS):
    """Enumerate feasible unions. Shared missing identities cost one slot once."""
    if not caps or min(caps) < 0 or max(caps) > 100:
        raise ValueError("Use a budget from 0 to 100 for the initial coverage study")
    decks = sorted(decks, key=lambda d: d.place)
    if len({d.place for d in decks}) != len(decks) or any(min(d.mass) < 0 for d in decks):
        raise ValueError("Duplicate placement or negative proxy share")
    gaps = sorted(set().union(*(d.gaps for d in decks)))
    flags = {k: 1 << i for i, k in enumerate(gaps)}
    masks = [sum(flags[k] for k in d.gaps) for d in decks]
    limit = max(caps)
    exact = [[None]*(limit+1) for _ in range(4)]

    def search(index, mask, places, na, us, large):
        cost = mask.bit_count()
        scores = (na, us, large, min(na, us, large))
        for col, value in enumerate(scores):
            old = exact[col][cost]
            if old is None or value > old[0] or (value == old[0] and places < old[1].places):
                exact[col][cost] = value, Plan(places, cost, (na, us, large))
        for j in range(index, len(masks)):
            together = mask | masks[j]
            if together.bit_count() <= limit:
                a, b, c = decks[j].mass
                search(j+1, together, tuple(sorted(places+(decks[j].place,))) if fixed else places+(decks[j].place,), na+a, us+b, large+c)
    # A free list with positive mass in every scenario strictly improves
    # all four objectives. Include these once instead of branching on each.
    fixed = [d for d in decks if not d.gaps and min(d.mass)>0]
    if fixed:
        decks = [d for d in decks if d not in fixed]
        masks = [sum(flags[k] for k in d.gaps) for d in decks]
    search(0, 0, tuple(d.place for d in fixed), *(sum(d.mass[c] for d in fixed) for c in range(3)))
    result = {}
    for scenario, line in zip((*COLUMNS, "worst_case"), exact):
        best = None
        for cap, entry in enumerate(line):
            if entry and (best is None or entry[0] > best[0]):
                best = entry
            if cap in caps:
                result[scenario, cap] = best[1]
    return result


def report(decks):
    proposals = frontier(decks)
    by_place = {d.place: d for d in decks}
    # A complete registration is still only a proxy for its legend. Leave
    # mass without a representative and unknown legend mass out of the sum.
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(("objective", "budget", "distinct_gaps", "na_proxy", "us_proxy", "large_only_proxy",
                "placements", "legends", "missing_names"))
    for (scenario, cap), plan in proposals.items():
        group = [by_place[p] for p in plan.places]
        names = sorted(set().union(*(d.gaps for d in group)))
        if len(names) != plan.count or plan.count > cap:
            raise AssertionError("Inconsistent plan output")
        w.writerow((scenario, cap, len(names), *(f"{n/SCALE:.9f}" for n in plan.mass),
                    " ".join(str(p) for p in plan.places), " | ".join(d.legend for d in group),
                    " | ".join(names)))
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the saved report without overwriting it")
    args = parser.parse_args()
    decks = read()
    output = report(decks)
    path = ROOT / "coverage_plan.csv"
    if args.check:
        if path.read_text(encoding="utf8") != output:
            raise SystemExit("Coverage plan is stale")
    else:
        path.write_text(output, encoding="utf8", newline="")
    print(f"{len(decks)} registrations, {len(set(d.legend for d in decks))} legends")
    print(f"NA forecast share with a list proxy {sum(d.mass[0] for d in decks)/SCALE:.2%}")
    for row in csv.DictReader(io.StringIO(output)):
        if row["objective"] == "na":
            print(row["budget"], row["distinct_gaps"], f"{float(row['na_proxy']):.2%}", row["legends"])


if __name__ == "__main__":
    main()
