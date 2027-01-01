"""Check that the reviewed FAQ assertions execute, using an isolated Rust copy."""
import csv
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

from mutations import ROOT, build


def instrument(src, cases, probes):
    mapping = {r["source"].split("/cards/")[-1]: r["tests"].split()
               for r in cases if r["scope"] == "direct"}
    if len({p["question"] for p in probes}) != 42:
        raise ValueError("Incomplete FAQ assertion inventory")
    wanted = defaultdict(list)
    for index, row in enumerate(probes):
        if row["test"] not in mapping.get(row["question"], []):
            raise ValueError("Unmapped assertion " + row["question"])
        wanted[row["test"]].append((index, row))
    remaining = set(wanted)
    for file in src.rglob("*.rs"):
        text = file.read_text(encoding="utf8")
        edits = defaultdict(list)
        for test in re.finditer(r"^( *)fn (\w+)\(\) \{(.*?)^\1}", text, re.M | re.S):
            name = test[2]
            if name not in wanted:
                continue
            if name not in remaining:
                raise ValueError("Ambiguous test " + name)
            remaining.remove(name)
            positions = defaultdict(list)
            for match in re.finditer(r"assert(?:_eq|_ne)?!\(.*?\);", test[3], re.S):
                key = " ".join(match[0].split())
                positions[key].append(test.start(3) + match.end())
            for index, row in wanted[name]:
                possible = positions[row["assertion"]]
                n = int(row["occurrence"])
                if not 0 < n <= len(possible):
                    raise ValueError(f"Missing assertion in {name}: {row['assertion']}")
                edits[possible[n-1]].append(index)
        if edits:
            for offset in sorted(edits, reverse=True):
                markers = "".join(f'eprintln!("FAQ_HIT_{i}");' for i in edits[offset])
                text = text[:offset] + markers + text[offset:]
            file.write_text(text, encoding="utf8")
    if remaining:
        raise ValueError("Missing tests " + str(sorted(remaining)))


def check_hits(probes, log):
    hits = set(map(int, re.findall(r"FAQ_HIT_(\d+)", log)))
    for i, row in enumerate(probes):
        if i not in hits:
            raise ValueError(f"Unreached assertion in {row['test']}: {row['assertion']}")


def verify():
    def load(name):
        with (ROOT/name).open(encoding="utf8") as src:
            return list(csv.DictReader(src, delimiter="\t"))

    probes = load("faq_assertions.tsv")
    (ROOT/"target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/"target", prefix="probes-") as td:
        tmp = Path(td)
        shutil.copytree(ROOT/"src", tmp/"src")
        for f in ["Cargo.toml", "Cargo.lock", "irelia.txt", "registrations.tsv", "pool.tsv", "catalog.tsv"]:
            shutil.copyfile(ROOT/f, tmp/f)
        instrument(tmp/"src", load("rules_cases.tsv"), probes)
        exe = build(tmp)
        tests = sorted({p["test"] for p in probes})
        run = subprocess.run([exe, "--test-threads=1", "--nocapture", *tests],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             cwd=ROOT, encoding="utf8", errors="replace", timeout=90)
        if run.returncode:
            raise RuntimeError(run.stdout[-1200:])
        check_hits(probes, run.stdout)
        print(len(probes), "assertion mappings executed in", len(tests), "tests")


if __name__ == "__main__":
    verify()
