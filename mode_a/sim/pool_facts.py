"""Join local identifiers to OpenRift factual metadata. Offline, no card text or images."""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parents[1] / "research/tmp"
gallery = {row["id"]: row for row in json.loads((CACHE/"gallery.json").read_text(encoding="utf-8-sig"))}
facts = {}
with (CACHE/"pool_facts.csv").open(encoding="utf-8-sig", newline="") as f:
    for row in csv.DictReader(f):
        code = row["code"].lower().removesuffix("-en")
        if code in facts and facts[code]["key"] != row["key"]:
            raise ValueError(code)
        facts[code] = row
rows = []
with (HERE/"catalog.tsv").open(encoding="utf8") as f:
    for name, ids, banned, frequency in csv.reader(f,delimiter="\t"):
        codes = [gallery[i]["publicCode"] for i in ids.split(",")]
        candidates = [facts[c.lower()] for c in codes if c.lower() in facts]
        if candidates:
            assert len({r["key"] for r in candidates}) == 1, name
            x = candidates[0]
            tags = x["tags"].replace("’","'").replace("�","'")
            attrs = [x["types"],x["supers"],x["domains"],tags,
                     x["energy"],x["power"],x["might"],x["bonus"],x["max"],x["extra"]]
        else:
            # These nine unjoined printings represent seven extra token/helper names.
            if name not in ("Recruit","Recruit (DE)","Recruit (NX)","Recruit (ZN)","Reflection","Sprite","XP Tracker"):
                raise ValueError(name)
            attrs = ["other","token","colorless","","","","","","0",""]
        rows.append([name,",".join(codes),*attrs])
with (HERE/"pool.tsv").open("w",encoding="utf8",newline="") as f:
    csv.writer(f,delimiter="\t",lineterminator="\n").writerows(rows)
print(len(rows),"catalog identities")

