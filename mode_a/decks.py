"""Create starting lists for experiments. This is a structural check, not a rules engine."""
from collections import Counter
import json
from pathlib import Path

from seeds import ZONES

ROOT = Path(__file__).parent
VEX_SOURCES = [
    "https://mobalytics.gg/riftbound/decks/vex-gloomist-na-regional-championship-top-8-bsweitz",
    "https://www.riftools.app/decklists/riftbound-regional-championship-north-america-2026/7-bsweitz-vex-gloomist",
]
# https://playriftbound.com/en-us/rules-hub/ 1v1 list effective 2026-11-23
BANNED = {
    "Called Shot", "Ekko, Recurrent", "Draven, Vanquisher", "Fight or Flight", "Scrapheap",
    "Stealthy Pursuer", "Stacked Deck", "Riven, Broken Blade", "Zhonya's Hourglass",
    "Stellacorn Herder", "Nocturne, Horrifying", "Rhasa the Sunderer", "Brynhir Thundersong",
    "Dazzling Aurora", "Baited Hook", "The Arena's Greatest", "Aspirant's Climb",
    "Dreaming Tree", "Obelisk of Power", "Reaver's Row", "Star Spring", "Emperor's Dais",
}


def clean(name):
    key = " ".join(name.replace("’", "'").split()).casefold()
    return "the dreaming tree" if key == "dreaming tree" else key


def check(deck):
    banned = {clean(n) for n in BANNED}
    copies = Counter()
    for zone, target in ZONES.items():
        cards = deck[zone]
        n = sum(cards.values())
        if (n > target if zone == "Sideboard" else n != target):
            raise ValueError((zone, n))
        for card, count in cards.items():
            if type(count) is not int or count < 1 or clean(card) in banned:
                raise ValueError((card, count))
            if zone in {"Champion", "Main Deck", "Sideboard"}:
                copies[clean(card)] += count
    if max(copies.values()) > 3 or len({clean(n) for n in deck["Battlefields"]}) != 3:
        raise ValueError("Review named copies or repeated battlefields")


def decks():
    data = json.loads((ROOT / "data" / "vegas_lists.json").read_text(encoding="utf-8"))
    for deck in data["lists"]:
        deck["source"] = data["source"]
        issues = deck.pop("size_issues")
        if issues:
            if (deck["rank"] != 7 or deck["Champion"] != {"Vex, Apathetic": 1}
                    or deck["Main Deck"].get("Vex, Apathetic") != 2
                    or issues != ["Main Deck has 40 cards, expected 39"]):
                raise ValueError((deck["rank"], issues))
            deck["Main Deck"]["Vex, Apathetic"] = 1
            deck["note"] = "Test variant. One main Vex plus the chosen champion per secondary sources."
            deck["variant_sources"] = VEX_SOURCES
        check(deck)
        yield deck


if __name__ == "__main__":
    lists = list(decks())
    (ROOT / "starting_lists.json").write_text(json.dumps(lists, indent=2) + "\n", encoding="utf-8")
    print(len(lists), "starting lists,", sum("note" in d for d in lists), "labeled test variants")
