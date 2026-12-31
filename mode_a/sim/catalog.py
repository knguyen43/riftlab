"""Index the local Radiance gallery and the 29 research registrations, without effect text."""
import collections
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from decks import BANNED, check, clean
from seeds import ZONES

gallery = json.loads((ROOT / "research/tmp/gallery.json").read_text(encoding="utf-8-sig"))
effects = json.loads((ROOT / "research/verified-card-effects.json").read_text(encoding="utf8"))["cards"]
by_id = {c["id"]: c for c in effects}
lists = json.loads((HERE.parent / "starting_lists.json").read_text(encoding="utf8"))
prints = collections.defaultdict(list)
for c in gallery:
    name = c["name"]
    types = [t["id"] for t in c["cardType"]["type"]]
    if "legend" in types:
        name = c["tags"]["tags"][-1] + ", " + name
    elif "unit" in types and c.get("subtitle"):
        name += ", " + c["subtitle"]
    if c["id"] in by_id:
        name = by_id[c["id"]]["name"]
    prints[clean(name)].append((name,c["id"]))
names = {k: v[0][0] for k,v in prints.items()}
for x in effects:
    names[clean(x["name"])] = x["name"]
import re
native = {clean(n) for n in re.findall(r'name:"([^"]+)"', (HERE / "src/data.rs").read_text(encoding="utf8"))}
assert len(native)==264
banned = {clean(n) for n in BANNED}
decks = {}
frequency = collections.Counter()
for d in lists:
    check(d)
    slots = [(zone,n,qty) for zone in ZONES for n,qty in d[zone].items()]
    members = {clean(n) for _,n,_ in slots}
    if missing := members - set(prints):
        raise ValueError(sorted(missing))
    frequency.update(members)
    decks[d['rank']] = slots
if len(decks)!=29 or len(frequency)!=347:
    raise ValueError("unexpected input revision")
def write(path, rows, delimiter):
    with (HERE / path).open("w",encoding="utf8",newline="") as f:
        csv.writer(f,delimiter=delimiter,lineterminator="\n").writerows(rows)
rows = [(names[k],','.join(sorted(cid for _,cid in prints[k])),int(k in banned),frequency[k])
        for k in sorted(prints)]
write("catalog.tsv",rows,"\t")
write("registrations.tsv",[(rank,zone,names[clean(n)],qty) for rank,slots in decks.items()
                           for zone,n,qty in slots],"\t")
review = [["placement","legend","distinct","missing_effects","missing_names"]]
for rank,slots in decks.items():
    members = {clean(n) for _,n,_ in slots}
    missing = sorted(members - native)
    review.append([rank,slots[0][1],len(members),len(missing)," | ".join(names[n] for n in missing)])
write("coverage.csv",review,",")
print(len(gallery),"printings",len(prints),"name groups",len(frequency),"required",
      len(set(frequency)&native),"native",len(set(frequency)-native),"missing")

