"""Index source evidence for the 29 registered lists. No card text is exported."""
import csv
import io
import re
import sys
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
FAQ = BASE.parents[1] / "research/tmp/faq"
URL = "https://www.riftboundfaq.com/rulings/"


def norm(name):
    return name.replace("’", "'").casefold().strip()


def build():
    ranks = defaultdict(list)
    with (BASE / "registrations.tsv").open(encoding="utf8") as src:
        for rank, zone, name, count in csv.reader(src, delimiter="\t"):
            if rank not in ranks[name]:
                ranks[name].append(rank)
    assert len(ranks) == 347 and len(set().union(*map(set, ranks.values()))) == 29
    with (BASE / "pool.tsv").open(encoding="utf8") as src:
        types = {row[0]: row[2] for row in csv.reader(src, delimiter="\t")}
    pages = {}
    for path in sorted(FAQ.glob("rulings__cards__*.txt")):
        lines = path.read_text(encoding="utf8").splitlines()
        if lines[4] in ("", "Cards"):
            raise ValueError(path)
        pages[norm(lines[4])] = URL + "cards/" + path.stem.split("__")[-1]
    errata = (FAQ / "rulings__card-text-updates.txt").read_text(encoding="utf8")
    changed = {norm(name) for name in re.findall(
        r"([^\n]+)\nCopy Anchor Link\nCard Database\nCurrent text", errata)}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["name", "kind", "ranks", "cached_faq", "cached_errata", "named_test_files"])
    tests = {}
    for path in sorted((BASE / "src").rglob("*.rs")):
        text = path.read_text(encoding="utf8")
        if "#[test]" in text:
            tests[path.relative_to(BASE).as_posix()] = text if "tests" in path.parts else text.split("#[test]",1)[1]
    for name in sorted(ranks):
        keys = [norm(name)]
        if types[name] == "legend":
            keys.append(norm(name.partition(", ")[2]))
        url = next((pages[key] for key in keys if key in pages), "")
        change = URL + "card-text-updates" if any(k in changed for k in keys) else ""
        refs = [f for f, text in tests.items() if f'"{name}"' in text]
        writer.writerow([name, types[name], " ".join(ranks[name]), url, change, " ".join(refs)])
    return out.getvalue()


if __name__ == "__main__":
    path = BASE / "rules_index.csv"
    result = build()
    if "--check" in sys.argv:
        if path.read_text(encoding="utf8") != result:
            raise SystemExit("Stale rules index")
    else:
        path.write_text(result, encoding="utf8", newline="")
