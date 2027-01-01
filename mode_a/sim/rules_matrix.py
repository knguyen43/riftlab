"""Run Rust rules witnesses, join mutation evidence and report deck coverage."""
import argparse
import csv
import io
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from faq_probes import verify
from mutations import FAULTS, ROOT
from rules_index import FAQ, build

SETUP = "registered_setup_is_blind_until_both_fields_are_committed"
PRINT = "registered_bills_and_types_reconcile_with_printed_pool"


def read(name, delimiter=","):
    with (ROOT/name).open(encoding="utf8") as src:
        return list(csv.DictReader(src, delimiter=delimiter))


def witnesses(log):
    summaries = re.findall(r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; .*?0 filtered out;", log, re.M)
    if "test result: FAILED" in log or not summaries or "declaration_matrix_in_both_seats ... ok" not in log:
        raise ValueError("Need successful full Rust test run including ignored tests")
    names = defaultdict(list)
    for full in re.findall(r"^test ([\w:]+) \.\.\. ok$", log, re.M):
        names[full.split("::")[-1]].append(full)

    if sum(map(int, summaries)) != sum(map(len, names.values())):
        raise ValueError("Truncated or mixed Rust log")

    def resolve(short):
        if len(names[short]) != 1:
            raise ValueError("Missing or ambiguous passing test: " + short)
        return names[short][0]
    return resolve


def verify_sources(urls):
    if (ROOT/"rules_index.csv").read_text(encoding="utf8") != build():
        raise ValueError("Regenerate rules_index.csv")
    return {url+"#"+anchor for url in urls for anchor in re.findall(
        r'<h2 id="(.*?)"', (FAQ/("rulings__cards__"+url.split("/")[-1]+".html"))
        .read_text(encoding="utf8"))}


def coverage(log, cached=False):
    resolve = witnesses(log)
    cards = read("rules_index.csv")
    ranks = defaultdict(set)
    with (ROOT/"registrations.tsv").open(encoding="utf8") as src:
        for rank, zone, name, count in csv.reader(src, delimiter="\t"):
            ranks[name].add(rank)
    decks = set().union(*ranks.values())
    if len(decks) != 29 or len(cards) != 347 or ranks != {
            c["name"]: set(c["ranks"].split()) for c in cards}:
        raise ValueError("Registrations and rules index disagree")
    urls = {c["cached_faq"]: c for c in cards if c["cached_faq"]}
    expected = {label: "shared" for label, *_ in FAULTS}
    expected.update({c["name"]: c["ranks"] for c in cards if c["kind"] == "spell"})
    mutants = read("mutations.csv")
    if len(mutants) != len(expected) or {m["mutant"]: m["ranks"] for m in mutants} != expected:
        raise ValueError("Incomplete or stale mutation inventory")
    killed_by = defaultdict(set)
    for m in mutants:
        if m["status"] != "killed" or not m["detecting_tests"]:
            raise ValueError("Undetected mutation: " + m["mutant"])
        for test in m["detecting_tests"].split():
            if resolve(test.split("::")[-1]) != test:
                raise ValueError("Stale mutation witness: " + test)
            killed_by[test].add(m["mutant"])

    counts = {rank: Counter() for rank in decks}
    rows = [["kind", "source", "card", "registration_ranks", "scope", "result",
             "rust_tests", "mutants_detected_by_these_tests"]]

    def add(kind, source, card, scope, tests):
        full = [resolve(s) for s in tests.split()]
        hits = sorted(set().union(*(killed_by[t] for t in full)))
        rows.append([kind, source, card["name"], card["ranks"], scope,
                     "passed" if full else "unverified", " ".join(full), " | ".join(hits)])
        for rank in card["ranks"].split():
            counts[rank][scope if kind == "faq" else kind] += 1

    seen = set()
    for case in read("rules_cases.tsv", "\t"):
        source, scope, tests = (case[k] for k in ("source", "scope", "tests"))
        if source in seen or scope not in {"direct", "partial", "outside", "gap"}:
            raise ValueError(source)
        if bool(tests) != (scope in {"direct", "partial"}):
            raise ValueError("Invalid witness mapping: " + source)
        seen.add(source)
        if source.startswith("CR "):
            add("core", source, {"name": "", "ranks": ""}, scope, tests)
        else:
            add("faq", source, urls[source.split("#")[0]], scope, tests)
    links = {s for s in seen if "#" in s}
    if len(links) != 113 or set(urls) != {s.split("#")[0] for s in links}:
        raise ValueError("Incomplete FAQ inventory")
    if cached and links != verify_sources(urls):
        raise ValueError("FAQ question inventory changed")
    for card in cards:
        add("inventory", "registrations.tsv", card, "metadata", SETUP+" "+PRINT)
        if card["cached_errata"]:
            add("errata", card["cached_errata"], card, "review", "")
        if card["kind"] == "spell":
            for rank in card["ranks"].split():
                counts[rank]["spell_mutations_killed"] += 1
    fields = "inventory direct partial gap outside errata spell_mutations_killed".split()
    summary = [["rank"] + fields]
    for rank in sorted(decks, key=int):
        if not counts[rank]["spell_mutations_killed"]:
            raise ValueError("No spell mutation for " + rank)
        summary.append([rank] + [counts[rank][k] for k in fields])
    return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutate", action="store_true", help="Run all mutation tests and refresh mutations.csv")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--check-sources", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Require direct FAQ coverage in pool")
    parser.add_argument("--log", type=Path, help="Reuse a full Rust test log from this revision")
    options = parser.parse_args()
    if options.mutate:
        if options.log:
            parser.error("Use a fresh baseline with --mutate")
        subprocess.run([sys.executable, "-B", "mutations.py", "--strict", "--out", "mutations.csv"],
                       cwd=ROOT, check=True)
    if options.log:
        data = options.log.read_bytes()
        log = data.decode("utf16" if data.startswith(b'\xff\xfe') else "utf8")
    else:
        log = subprocess.check_output(["cargo", "test", "--lib", "--offline", "--locked",
                                       "--release", "--target-dir", "target/qa-validation",
                                       "--", "--include-ignored"], cwd=ROOT, encoding="utf8")
    matrix, decks = coverage(log.replace("\r\n", "\n"), options.check_sources)
    counts = Counter(row[4] for row in matrix if row[0] == "faq")
    if options.strict:
        if counts["gap"] or counts["partial"]:
            raise SystemExit("Incomplete direct FAQ coverage")
        verify()
    for filename, rows in [("rules_matrix.csv", matrix), ("deck_matrix.csv", decks)]:
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(rows)
        path = ROOT/filename
        if options.check:
            if path.read_text(encoding="utf8") != buf.getvalue():
                raise SystemExit("Stale " + filename)
        else:
            path.write_text(buf.getvalue(), encoding="utf8", newline="")
    print(len(decks)-1, "decks. FAQ", dict(counts))


if __name__ == "__main__":
    main()
