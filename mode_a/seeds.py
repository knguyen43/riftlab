"""Extract the card counts from Riot's public Best-Ofs tables, without player identifiers."""
import html
import json
import re
import sys
from pathlib import Path

SOURCE = "https://playriftbound.com/en-us/news/announcements/best-ofs-for-the-north-american-championship/"
ZONES = {"Legend": 1, "Champion": 1, "Main Deck": 39, "Battlefields": 3, "Rune Pool": 12, "Sideboard": 10}


def parse(page):
    seeds = []
    for table in re.findall(r"<table\b[^>]*>(.*?)</table>", page, re.S):
        if "<strong>Sideboard:" not in table:
            continue
        plain = html.unescape(re.sub(r"<[^>]+>", "\n", table)).replace("\xa0", " ")
        lines = [line.strip() for line in plain.splitlines() if line.strip()]
        rank = int(lines[lines.index("Overall Ranking:") + 1].strip("# "))
        deck = {zone: {} for zone in ZONES}
        zone = None
        for line in lines:
            if line.rstrip(":") in ZONES:
                zone = line.rstrip(":")
            elif zone:
                qty, name = line.split(" ", 1)
                cards = deck[zone]
                cards[name] = cards.get(name, 0) + int(qty)
        issues = []
        for zone, target in ZONES.items():
            count = sum(deck[zone].values())
            if count != target and not (zone == "Sideboard" and count <= target):
                issues.append(f"{zone} has {count} cards, expected {target}")
        entry = {"rank": rank, "size_issues": issues, **deck}
        if entry not in seeds:
            if issues:
                print(rank, issues)
            seeds.append(entry)
    if not seeds or len({d["rank"] for d in seeds}) != len(seeds):
        raise ValueError([(d["rank"], next(iter(d["Legend"]))) for d in seeds])
    return sorted(seeds, key=lambda row: row["rank"])


if __name__ == "__main__":
    decks = parse(sys.stdin.buffer.read().decode("utf-8-sig"))
    print("Published lists", len(decks), "distinct legends", len({next(iter(d["Legend"])) for d in decks}))
    path = Path(__file__).parent / "data" / "vegas_lists.json"
    path.write_text(json.dumps({"source": SOURCE, "lists": decks}, indent=2) + "\n", encoding="utf-8")
