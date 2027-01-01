"""Static V2 card features keyed by rl_actor's visible card IDs.

DEFS supplies the order and playable flags. pool.tsv supplies factual attributes.
Run python -B -m mode_a.card_knowledge --refresh with the local gallery cache to
rebuild card_mechanics.tsv. Normal training needs only the checked-in files.

Mechanic features describe mentions in rules and granted effects after removing
parenthetical reminders. They deliberately do not determine legality or encode
exact programs, controllers, timing conditions or effect magnitudes. For example,
a Deathknell listener and a card with Deathknell can share a keyword feature.
"""
import argparse
import csv
import html
import json
import re
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
SIM = ROOT / "sim"
MECHANICS = ROOT / "card_mechanics.tsv"
KW = ("accelerate ambush assault backline buff burn deathknell deflect deploy "
      "empower empowered equip flow ganking hunt legion level mighty predict "
      "quick-draw repeat shield show_off stun tank temporary vision weaponmaster").split()
EFFECTS = {
    "draw": r"\bdraw\b", "discard": r"\bdiscard\b", "recycle": r"\brecycle\b",
    "reveal": r"\b(reveal|look at)\b", "channel": r"\bchannel\b",
    "return_hand": r"\breturn\b[^.]*\bhand\b", "recall": r"\brecall\b",
    "move": r"\bmov(e|es|ed|ing)\b", "swap": r"\bswap\b",
    "ready": r"\bready\b", "exhaust": r"\bexhaust\b|:rb_exhaust:",
    "damage": r"\b(damage|deals?|dealt)\b", "kill": r"\bkill\b", "banish": r"\bbanish\b",
    "counter": r"\bcounter\b", "copy": r"\bcop(y|ies)\b",
    "replacement": r"\binstead\b|\bwould die\b",
    "bonus": r"\+\s*(\d+|x)?\s*(\{might\}|:rb_might:)",
    "penalty": r"-\s*(\d+|x)?\s*(\{might\}|:rb_might:)",
    "token": r"\btoken(s)?\b", "gold": r"\bgold\b", "xp": r"\bxp\b",
    "discount": r"\bcosts?\b[^.]*\b(less|reduced)\b|\bignoring\b[^.]*\bcost",
    "surcharge": r"\bcosts?\b[^.]*\b(?<!no )(?<!or )more\b", "extra_cost": r"\badditional cost",
    "trigger_play": r"\bwhen(?:ever)?\b[^,.]*\bplay(?:ed|s)?\b",
    "hold": r"\bholds?\b", "conquer": r"\bconquers?\b",
    "attack": r"\battack(?:s|ing|er)?\b", "defend": r"\bdefend(?:s|ing|er)?\b",
    "friendly": r"\bfriendly\b", "enemy": r"\b(enem(y|ies)|opponent)\b",
    "attachment": r"\b(attach|detach|attached)\b", "trash": r"\btrash\b",
    "choice": r"\bchoose\b", "optional": r"\bmay\b",
}
KINDS = ("unit", "gear", "spell", "rune", "battlefield", "legend")
FLAGS = ("equipment", "action", "reaction", "hidden")
DOMAINS = ("calm", "chaos", "fury", "body", "mind", "order")
TAGS = ("Mech", "Dragon", "Spirit", "Pirate", "Poro", "Yordle", "Bird", "Cat")
FEATURE_NAMES = (("energy", "power", "might") + KINDS + FLAGS + ("champion", "signature")
                 + DOMAINS + TAGS + tuple("kw_"+k for k in KW) + tuple(EFFECTS))
SOURCE = (SIM/"src/data.rs").read_text(encoding="utf8")
DEFS = re.findall(r'^    Def \{ name:(".*?"), domain:(.*?) \},$', SOURCE, re.M)
CARD_NAMES = ("",) + tuple(json.loads(s) for s, _ in DEFS)
if len(CARD_NAMES) != 348 or len(set(CARD_NAMES)) != 348:
    raise ValueError("Expected 347 distinct Rust definitions")


def _read(file):
    with file.open(encoding="utf8") as f:
        return list(csv.reader(f, delimiter="\t"))


def _mechanics(text):
    text = html.unescape(re.sub(r"<[^>]*>", " ", text)).lower()
    text = re.sub(r"\([^()]*\)", "", text)
    keywords = {s.replace(" ", "_")
                for s in re.findall(r"\[([a-z -]+?)(?: \d+)?\]", text)}
    return (["kw_"+k for k in KW if k in keywords]
            + [k for k, pattern in EFFECTS.items() if re.search(pattern, text)])


def refresh():
    research = ROOT.parent/"research"
    gallery = json.loads((research/"tmp/gallery.json").read_text(encoding="utf-8-sig"))
    prints = {c["id"]: c for c in gallery}
    fixed = json.loads((research/"verified-card-effects.json").read_text(encoding="utf8"))
    overrides = {c["name"]: c for c in fixed["cards"]}
    codes = {name: ids.split(",")[0] for name, ids, *_ in _read(SIM/"catalog.tsv")}
    rows = []
    for name in CARD_NAMES[1:]:
        card = prints[codes[name]]
        if card["name"].lower() not in name.lower():
            raise ValueError(name)
        original = overrides.get(name, {})
        text = original.get("effectiveText") or (card.get("text") or {}).get("richText", {}).get("body", "")
        grant = original.get("grantedEffectText") or (card.get("effect") or {}).get("richText", {}).get("body", "")
        rows.append([name, card["publicCode"], " ".join(_mechanics(text+" "+grant))])
    with MECHANICS.open("w", encoding="utf8", newline="") as f:
        for row in rows:
            quote = csv.QUOTE_MINIMAL if row[2] else csv.QUOTE_ALL
            csv.writer(f, delimiter="\t", lineterminator="\n", quoting=quote).writerow(row)


def card_features():
    """Return float32 [348,F]. Row 0 is reserved for missing and invisible cards."""
    pool = {r[0]: r for r in _read(SIM/"pool.tsv")}
    tags = _read(MECHANICS)
    if [row[0] for row in tags] != list(CARD_NAMES[1:]):
        raise ValueError("Mechanics and Rust IDs differ")
    legends = {name for _, zone, name, _ in _read(SIM/"registrations.tsv") if zone == "Legend"}
    rust = re.search(r"const LEGENDS: &\[usize\] = &\[(.*?)\]", SOURCE)[1]
    if {CARD_NAMES[int(i)+1] for i in rust.split(",")} != legends or len(legends) != 28:
        raise ValueError("Legend IDs disagree with registrations")
    features = np.zeros((348, len(FEATURE_NAMES)), dtype=np.float32)
    for i, (name, code, labels) in enumerate(tags, 1):
        row = pool[name]
        fields = dict(p.split(":", 1) for p in ("domain:"+DEFS[i-1][1]).split(", "))
        attrs = [int(x or 0) for x in (row[6], row[7], row[8] or row[9])]
        kinds = row[2].split(",")
        if (code not in row[1].split(",") or attrs != [int(fields[k]) for k in FEATURE_NAMES[:3]]
                or any((k in kinds) != (fields[k] == "true") for k in KINDS[:3])
                or ("legend" in kinds) != (name in legends)):
            raise ValueError("Factual attributes disagree for "+name)
        bits = set(kinds + row[4].split(",") + labels.split())
        bits.update(k for k in FLAGS if fields[k] == "true")
        bits.update(k for k in TAGS if k in row[5].split(","))
        if row[3] in ("champion", "signature"):
            bits.add(row[3])
        if not bits <= set(FEATURE_NAMES) | {"colorless"}:
            raise ValueError("Unrecognized attributes for "+name)
        features[i, :3] = np.array(attrs) / [10, 3, 12]
        features[i, 3:] = [k in bits for k in FEATURE_NAMES[3:]]
    return features


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    if parser.parse_args().refresh:
        refresh()
    print(card_features().shape)
