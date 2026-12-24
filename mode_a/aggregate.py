"""Reduce a public Riot tournament HTML page on stdin. Never store player data."""
import json
import re
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).parent / "data"


def read_page(html):
    decoder = json.JSONDecoder()
    chunks = []
    for marker in re.finditer(r"self\.__next_f\.push\(\[1,", html):
        chunk, _ = decoder.raw_decode(html, marker.end())
        chunks.append(chunk)
    page = "".join(chunks)

    def read(key):
        marker = f'"{key}":'
        return decoder.raw_decode(page, page.index(marker) + len(marker))[0]

    return read("tournamentParticipants"), read("stages")[0]["sections"][0]["rounds"]


def aggregate(participants, rounds, names, players):
    standings = rounds[0]["endOfRoundStandings"]
    ids = {row["esportsTeamId"] for row in standings}
    if len(ids) != players or len(standings) != players or rounds[0]["roundNumber"] != 1:
        raise ValueError("Review opening standings and event size before replacing the snapshot")
    deck = {}
    for person in participants:
        team = person["esportsTeamId"]
        if team in ids:
            config = person["player"].get("tournamentConfig") or {}
            code = (config.get("deck") or {}).get("legend")
            if team in deck:
                raise ValueError("Duplicate roster ID")
            deck[team] = names[code] if code and code != "none" else "Unknown"
    field = Counter(deck.get(team, "Unknown") for team in ids)
    totals = Counter()
    outcomes = Counter()
    seen = set()
    for rd in rounds:
        for match in rd["matches"]:
            key = match["esportsMatchId"]
            if key in seen:
                raise ValueError("Duplicate Swiss match")
            seen.add(key)
            results = {t["esportsTeamId"]: t["outcome"] for t in match["teamOutcomes"]}
            if len(results) != 2 or not results.keys() <= ids:
                totals["bye_or_outside_field"] += 1
                continue
            if set(results.values()) != {"WIN", "LOSS"}:
                totals["draw_or_other"] += 1
                continue
            win = next(team for team, result in results.items() if result == "WIN")
            loss = next(team for team, result in results.items() if result == "LOSS")
            a, b = deck.get(win, "Unknown"), deck.get(loss, "Unknown")
            if "Unknown" in (a, b):
                totals["unknown_legend"] += 1
            elif a == b:
                totals["mirror"] += 1
            else:
                outcomes[a, b] += 1
                totals["decisive_nonmirror"] += 1
    return {
        "field": dict(sorted(field.items())),
        "swiss_rounds": len(rounds),
        "records": len(seen),
        "breakdown": dict(sorted(totals.items())),
        "winner_loser_count": [[a, b, count] for (a, b), count in sorted(outcomes.items())],
    }


if __name__ == "__main__":
    events = json.loads((DATA / "events.json").read_text())
    event = next(e for e in events if e["key"] == sys.argv[1])
    names = json.loads((DATA / "legends.json").read_text())
    raw = sys.stdin.buffer.read().decode("utf-8-sig")
    if not event["source"].startswith("https://playriftbound.com/") or event["source"].split("/")[-1] not in raw:
        raise ValueError("Wrong event source")
    result = aggregate(*read_page(raw), names, event["players"])
    if result["field"].get("Unknown", 0) > event["players"] / 3:
        raise ValueError("Missing legend data. Inspect the source before replacing this event.")
    print(event["key"], sum(result["field"].values()), result["field"].get("Unknown", 0),
          result["breakdown"], Counter(result["field"]).most_common(6))
    (DATA / (event["key"] + ".json")).write_text(
        json.dumps(result, indent=2).replace("\n      ", " ").replace("\n    ]", " ]") + "\n",
        encoding="utf-8",
    )
