"""First-order runtime mutation testing. Only the disposable Rust copy is instrumented."""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# label, source, original expression, replacement. Each site must match exactly once.
FAULTS = [
    ("opening-hand", "engine", "self.draw(seat, 4);", "self.draw(seat, 3);"),
    ("mulligan-three", "engine", "m.count_ones() <= 2", "m.count_ones() <= 3"),
    ("second-player-rune", "engine", "p != self.first_player && self.turns_taken[p] == 1", "false"),
    ("hand-leak", "view", "Hand => <<c.known_to[v]>>,", "true"),
    ("hidden-leak", "view", "c.owner == v || c.known_to[v] || self.look_hidden_until[v] == Some(self.turn)", "true"),
    ("wyvern-bonus", "board", "count.saturating_add(bonus)", "count"),
    ("wyvern-ready", "board", "exhausted || index >= count", "exhausted"),
    ("irelia-ready", "board", 'actor == self.cards[cid].owner && self.name(cid) == "Irelia, Fervent"', "false"),
    ("eye-movement", "board", 'self.name(g) == "Eye of the Herald"', "false"),
    ("attachment-follow", "board", "gear.zone = dest;", "()"),
    ("lair-declaration", "board", "(standard || actor.is_some())\n            && matches!(card.zone,Field(f) if self.field_name(f)==\"Vilemaw's Lair\")", 'matches!(card.zone,Field(f) if self.field_name(f)=="Vilemaw\'s Lair")'),
    ("abandon-flow", "effects", "if <<target.flow>> {", "false"),
    ("stale-target", "effects", "self.cards[cid].incarnation == saved", "true"),
    ("hall-might", "effects", "self.cards[id].owner == p && self.cards[id].zone == Field(item.data.field)", "false"),
    ("vex-surcharge", "competitive", "c.energy = c.energy.saturating_add(1);", "()"),
    ("alpha-live-might", "competitive/hunt", "self.might(id).max(0)", "1"),
    ("smite-replacement", "competitive/burrow", "self.cards[u].smite = true;", "()"),
    ("smite-damage", "competitive/burrow", "self.deal_from(p, u, 3)", "self.deal_from(p, u, 2)"),
    ("karthus-deaths", "competitive/mirror", "lost[p] += 1;", "()"),
    ("switcheroo-invert", "expansion", "self.might(b) - self.might(a)", "self.might(a) - self.might(b)"),
    ("gust-boundary", "expansion", "self.might(a) <= 3", "self.might(a) < 3"),
    ("akshan-attachments", "competitive/duel", "self.move_cards(&[g], Base, p);", "self.cards[g].zone = Base;"),
    ("weaponmaster-free", "competitive/storm", "self.resolve_weaponmaster(item, g, u);", "self.attach(g,u);"),
    ("glory-tax", "cast", '<<Cost::FREE>>\n        } else {\n            cost\n        };\n        if def.name == "Showstopper"', "return true"),
    ("token-history", "competitive/soldier", "self.pair_mut().circle[p][f] = true;", "()"),
    ("sky-discount", "competitive", "best.clamp(0, 255) as u8", "0"),
    ("hold-discount", "competitive", 's.circle[p].iter().any(|&x| x)', "false"),
    ("heron-expiry", "competitive", "pair.heron[p] = 0;", "()"),
    ("channel-ready", "engine", "Event::Channel(p, n, tapped) => <<self.channel(p, n, tapped)>>,", "self.channel(p, n, false)"),
    ("permanent-heron", "competitive", "self.pair_mut().heron[p] += 1", "()"),
    ("permanent-vex-block", "engine", "self.cards[id].move_blocked_by[p] = true;", "()"),
    ("permanent-sovereign", "competitive/wild", "\"Azir, Sovereign\" => <<Some(\"sovereign\")>>,", "None"),
    ("permanent-isolation", "competitive/wild", "self.add_trigger(\"isolated\", c.owner, Some(id), Data::default());", "()"),
    ("permanent-ezreal", "competitive/void", "self.name(id) == \"Ezreal, Prodigy\"", "false"),
    ("permanent-restorationist", "competitive/shared", "self.add_trigger(\"restore\", p, Some(i), Data::default());", "()"),
    ("permanent-lunari", "board", "self.add_trigger(\"lunari\", self.cards[u].owner, Some(u), Data::default());", "()"),
    ("permanent-wyvern", "board", "self.name(u) == \"Seraphic Wyvern\"", "false"),
    ("replace-guardian-recall", "board", "self.recall(unit);", "()"),
    ("replace-guardian-gear", "board", "self.kill(gear, None);", "()"),
    ("replace-guardian-heal", "board", "self.cards[unit].clear_damage();", "()"),
    ("replace-smite-decision", "engine", "Smite(id, b) => {\n                if <<a == YES>> {", "a != YES"),
    ("replace-sett", "board", "if <<self.can_sett(cid)>> {", "false"),
    ("replace-wave", "board", "if <<ids.len() > 1>> {\n            for p in [self.current_turn_player", "false"),
    ("replace-layer", "board", "if <<self.replace_kill(cid)>> {", "false"),
    ("order-turn", "engine", "let p = <<self.current_turn_player>>;\n                let owner = if self", "1 - self.current_turn_player"),
    ("order-batches", "engine", "self.pending.iter().map(|t| t.batch).min().unwrap()", "self.pending.iter().map(|t| t.batch).max().unwrap()"),
    ("order-player-choice", "effect_bridge", "self.pending.remove(<<ids[index]>>)", "ids[0]"),
    ("order-controller", "engine", "t.batch == oldest && t.controller == owner", "t.batch == oldest"),
    ("order-replay", "cast", "play.batch = self.batch;", "play.batch = 0;"),
]


def patch(folder):
    with (ROOT/"rules_index.csv").open(encoding="utf8") as stream:
        cards = list(csv.DictReader(stream))
    spells = {r["name"]: r["ranks"] for r in cards if r["kind"] == "spell"}
    ranks = {rank for r in cards for rank in r["ranks"].split()}
    if ranks != {rank for group in spells.values() for rank in group.split()}:
        raise ValueError("spell mutations do not span the registration pool")
    jobs = {}
    for label, file, old, new in FAULTS:
        path = folder/"src"/(file+".rs")
        text = path.read_text(encoding="utf8")
        # Angle markers disambiguate a site, e.g. an expression inside a match arm.
        prefix = suffix = ""
        if "<<" in old:
            prefix, rest = old.split("<<")
            old, suffix = rest.split(">>")
        elif old.endswith(";"):
            suffix = ";"
            old, new = old[:-1], new.removesuffix(";")
        key = prefix+old+suffix
        if text.count(key) != 1:
            raise ValueError(f"{label}: {text.count(key)} matches")
        expr = f'(if crate::qa_hit("{label}") {{ {new} }} else {{ {old} }})'
        text = text.replace(key, prefix+expr+suffix, 1)
        path.write_text(text, encoding="utf8")
        jobs[label] = "shared"
    path = folder/"src/effects.rs"
    text = path.read_text(encoding="utf8")
    marker = "fn resolve_effect(&mut self, item: &mut Item) {"
    assert text.count(marker) == 1
    path.write_text(text.replace(marker, marker + '\n        if item.kind == "spell" && crate::qa_hit(item.name) {return;}'), encoding="utf8")
    with (folder/"src/lib.rs").open("a", encoding="utf8") as dst:
        dst.write("""
fn qa_hit(name: &str) -> bool {
    use std::sync::{OnceLock, Once};
    static NAME: OnceLock<String> = OnceLock::new();
    static HIT: Once = Once::new();
    let hit = NAME.get_or_init(||std::env::var("RIFTLAB_MUTANT").unwrap_or_default()) == name;
    if hit { HIT.call_once(||eprintln!("RIFTLAB_MUTATION_REACHED")); }
    hit
}
""")
    return {**jobs, **spells}


def build(folder):
    cmd = ["cargo","test","--lib","--release","--offline","--locked","--no-run",
           "--message-format=json", "--target-dir", str(folder/"build")]
    exe = None
    run = subprocess.run(cmd, cwd=folder, text=True, encoding="utf8", stdout=subprocess.PIPE)
    for line in run.stdout.splitlines():
        msg = json.loads(line)
        if msg.get("reason") == "compiler-message" and msg["message"]["level"] == "error":
            print(msg["message"]["rendered"])
        if msg.get("executable"):
            exe = msg["executable"]
    run.check_returncode()
    if not exe:
        raise RuntimeError("no Rust test binary")
    return exe


def execute(exe, name="", timeout=45):
    env = {k:v for k,v in os.environ.items() if not k.startswith("RIFTLAB_")}
    env["RIFTLAB_MUTANT"] = name
    result = subprocess.run([exe, "--test-threads=2", "--nocapture",
                             "--skip", "declaration_matrix_in_both_seats",
                             "--skip", "registered_fields_and_sideboards_across_matches",
                             "--skip", "short_deck_sweep"], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf8", errors="replace", timeout=timeout)
    log = result.stdout
    summary = re.search(r"test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed;", log)
    if not summary or result.returncode not in (0, 101):
        raise RuntimeError(log[-1000:])
    failed = re.findall(r"^    ([\w:]+)$", log.split("\nfailures:\n")[-1], re.M) if result.returncode else []
    if len(failed) != int(summary[2]):
        raise RuntimeError(log[-900:])
    return sum(map(int, summary.groups())), "RIFTLAB_MUTATION_REACHED" in log, failed, log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", action="append")
    parser.add_argument("--out", type=Path, default=ROOT/"target/mutations.csv")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    (ROOT/"target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/"target", prefix="mut-") as td:
        tmp = Path(td)
        shutil.copytree(ROOT/"src", tmp/"src")
        for f in ["Cargo.toml","Cargo.lock","irelia.txt", "registrations.tsv","pool.tsv","catalog.tsv"]:
            shutil.copyfile(ROOT/f, tmp/f)
        jobs = patch(tmp)
        if args.only:
            jobs = {k:jobs[k] for k in args.only}
        exe = build(tmp)
        count, hit, failed, log = execute(exe)
        if hit or failed or not count:
            raise RuntimeError("unclean baseline " + log[-800:])
        print("Baseline passed", count, flush=True)
        results = []
        for label, ranks in jobs.items():
            total, hit, failed, log = execute(exe, label)
            if total != count or (failed and not hit):
                raise RuntimeError(f"inconsistent run {label}")
            status = "killed" if failed else "survived" if hit else "unreached"
            print(label, status, len(failed), flush=True)
            results.append([label,ranks,status,count," ".join(sorted(failed))])
        with args.out.open("w", encoding="utf8", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(["mutant","ranks","status","tests","detecting_tests"])
            writer.writerows(results)
        if args.strict and any(r[2] != "killed" for r in results):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
