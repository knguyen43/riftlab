"""Audit the local source records for non-executable cards in coverage.csv."""
import csv
import html
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parents[1] / "research" / "tmp"


def has_text(card, field):
    rich = (card.get(field) or {}).get("richText") or {}
    return bool(html.unescape(re.sub("<[^>]+>", "", rich.get("body") or "")).strip())


def main():
    gallery = {c["id"]: c for c in json.loads((CACHE / "gallery.json").read_text(encoding="utf-8-sig"))}
    with (HERE / "catalog.tsv").open(encoding="utf8") as f:
        ids = {name: keys.split(",") for name, keys, *_ in csv.reader(f, delimiter="\t")}
    with (HERE / "coverage.csv").open(encoding="utf-8-sig", newline="") as f:
        lists = list(csv.DictReader(f))
    counts = Counter(name for row in lists for name in set(row["missing_names"].split(" | ")) if name)
    totals = Counter()
    with (HERE / "source_audit.csv").open("w", encoding="utf8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["name", "decklists", "gallery_ids_found", "gallery_ids_missing",
                      "has_text", "has_effect_field", "has_type", "has_domain"])
        for name in sorted(counts, key=lambda n: (-counts[n], n)):
            found = [key for key in ids.get(name, []) if key in gallery]
            missing = [key for key in ids.get(name, []) if key not in gallery]
            cards = [gallery[key] for key in found]
            flags = dict(text=any(has_text(c, "text") for c in cards),
                         effect=any(has_text(c, "effect") for c in cards),
                         type=any((c.get("cardType") or {}).get("type") for c in cards),
                         domain=any((c.get("domain") or {}).get("values") for c in cards))
            totals.update(flags)
            totals["matched"] += bool(cards)
            out.writerow([name, counts[name], " ".join(found), " ".join(missing), *flags.values()])
            if not (flags["text"] or flags["effect"]) or not flags["type"] or not flags["domain"]:
                print(name, flags)
    print(len(lists), "lists,", len(counts), "names,", dict(totals))


if __name__ == "__main__":
    main()
