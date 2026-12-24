"""Offline post-ban Radiance field estimates and descriptive Swiss matchups."""
import csv
import json
import math
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"
AS_OF = date(2026, 12, 22)
BAN_DATE = date(2026, 11, 23)


def snapshots():
    events = {}
    for event in json.loads((DATA / "events.json").read_text()):
        key = event["key"]
        row = json.loads((DATA / (key + ".json")).read_text(encoding="utf-8"))
        if key in events or not BAN_DATE <= date.fromisoformat(event["date"]) <= AS_OF:
            raise ValueError(f"Duplicate or ineligible event {key}")
        if sum(row["field"].values()) != event["players"] or min(row["field"].values()) <= 0:
            raise ValueError(f"Review standings for {key}")
        events[key] = {**event, **row}
    return events


def weights(events, half_life=21, bonus=1.5, side_factor=0.6):
    """Dampen the influence of multiple draws from the same convention."""
    counts = Counter(e["weekend"] for e in events.values())
    raw = {}
    for key, event in events.items():
        age = (AS_OF - date.fromisoformat(event["date"])).days
        n = event["players"]
        raw[key] = (
            math.sqrt(n / counts[event["weekend"]])
            * (bonus if n >= 500 else 1)
            * (side_factor if event["kind"] == "side" else 1)
            * 2 ** (-age / half_life)
        )
    total = sum(raw.values())
    return {key: score / total for key, score in raw.items()}


def forecast(events, **params):
    field = Counter()
    for key, w in weights(events, **params).items():
        event = events[key]
        for name, n in event["field"].items():
            field[name] += w * n / event["players"]
    return field


def swiss(events):
    """Pool raw records, each played matchup counted once, no invented Baltimore games."""
    counts = Counter()
    for e in events.values():
        for a, b, n in e.get("winner_loser_count", []):
            counts[a, b] += n
    return counts


def screen(name, field, counts, shrinkage=20):
    # A testing priority only. Missing pairs (including mirrors) default to 50%.
    estimate, coverage = 0.5, 0
    for opponent, share in field.items():
        wins, losses = counts[name, opponent], counts[opponent, name]
        n = wins + losses
        if n:
            coverage += share
            estimate += share * (wins - n / 2) / (n + shrinkage)
    return estimate, coverage


def save(filename, header, rows):
    with (ROOT / filename).open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main():
    events = snapshots()
    us = {k: e for k, e in events.items() if e["country"] == "US"}
    main_events = {k: e for k, e in events.items() if e["kind"] != "side"}
    large = {k: e for k, e in events.items() if e["players"] >= 500}
    scenarios = {
        "na": forecast(events), "us": forecast(us), "no_sides": forecast(main_events),
        "large_only": forecast(large), "no_bonus": forecast(events, bonus=1),
        "short_decay": forecast(events, half_life=7),
    }
    field = scenarios["na"]
    shares = weights(events)
    save("events.csv", ["event", "start", "entries", "unknown", "na_weight", "source"],
         [(k, e["date"], e["players"], e["field"].get("Unknown", 0), round(shares[k], 8), e["source"])
          for k, e in events.items()])
    save("field.csv", ["legend", *scenarios, *("n_" + k for k in events)],
         [[name, *(round(s[name], 8) for s in scenarios.values()),
           *(e["field"].get(name, 0) for e in events.values())] for name, _ in field.most_common()])
    counts = swiss(events)
    pairs = sorted({tuple(sorted((a, b))) for a, b in counts})
    save("matchups.csv", ["legend_a", "legend_b", "a_wins", "b_wins"],
         [(a, b, counts[a, b], counts[b, a]) for a, b in pairs])
    wins = Counter()
    losses = Counter()
    for (a, b), n in counts.items():
        wins[a] += n
        losses[b] += n
    tests = []
    for name in sorted(set(wins) | set(losses)):
        n = wins[name] + losses[name]
        estimate, coverage = screen(name, field, counts)
        tests.append([name, wins[name], losses[name], round(wins[name] / n, 6), round(coverage, 6),
                      round(estimate, 6), round(screen(name, scenarios["us"], counts)[0], 6),
                      round(screen(name, field, counts, 10)[0], 6), round(screen(name, field, counts, 40)[0], 6)])
    tests.sort(key=lambda row: -row[5])
    save("screen.csv", ["legend", "wins", "losses", "raw_decisive_rate", "opponent_mass_observed",
                        "na_screen", "us_field_screen", "na_shrink10", "na_shrink40"], tests)
    sensitivity = []
    for skip in [*events, "vegas"]:
        other = {k: e for k, e in events.items() if k != skip and e["weekend"] != skip}
        subfield, matches = forecast(other), swiss(other)
        ranking = sorted(((screen(d, subfield, matches)[0], d) for d in subfield if d != "Unknown"),
                         reverse=True)
        sensitivity.append([skip, sum(matches.values()), *(name for score, name in ranking[:5])])
    save("sensitivity.csv", ["omitted", "matches", "first", "second", "third", "fourth", "fifth"], sensitivity)
    print(sum(e["players"] for e in events.values()), "entries,", sum(counts.values()), "decisive nonmirrors")
    print("North America including Mexico, with a separate US forecast")
    for name, share in field.most_common(15):
        print(f"{name:26s} {share:6.2%}  US {scenarios['us'][name]:6.2%}")
    print("Hypotheses for testing, not predicted win rates")
    for name, w, l, _, _, score, *_ in tests[:8]:
        print(f"{name:26s} {w:3}-{l:<3}  {score:6.2%}")


if __name__ == "__main__":
    main()
