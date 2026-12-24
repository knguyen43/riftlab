"""Compare the supplied mirror against a trusted local Git revision, offline."""
from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
FLAGS = ["--edition=2021", "-Copt-level=3", "-Coverflow-checks=yes", "-Ccodegen-units=1"]


def run(*args, **kwargs):
    env = os.environ.copy()
    local = ROOT.parents[1] / ".tools"
    if (local / "cargo/bin/rustc.exe").is_file() and (local / "rustup").is_dir():
        env.update(CARGO_HOME=str(local / "cargo"), RUSTUP_HOME=str(local / "rustup"))
        env["PATH"] = str(local / "cargo/bin") + os.pathsep + env.get("PATH", "")
        # Windows looks up an executable before applying the child's PATH.
        if args[0] == "rustc":
            args = (local / "cargo/bin/rustc.exe", *args[1:])
    return subprocess.run(args, cwd=ROOT, env=env, check=True, **kwargs)


def stress_stats(line: str, expected_games: int) -> tuple[str, int]:
    match = re.fullmatch(
        r"(\d+ games \[\d+, \d+\], \d+ decisions \(\d+ forced\)), "
        r"[0-9.]+s, (\d+) decisions/s, [0-9.]+ games/s", line.strip()
    )
    if not match or not match[1].startswith(f"{expected_games} games ") or int(match[2]) < 1:
        raise ValueError("Malformed native stress output")
    return match[1], int(match[2])


def balanced_runs(games: int, measure) -> tuple[str, list[list[int]]]:
    # Run the same workload in each position. Reverse the order on block two.
    rates = [[], []]
    reference = None
    for side in (0, 1, 1, 0, 1, 0, 0, 1):
        counts, rate = stress_stats(measure(side), games)
        if reference is None:
            reference = counts
        if reference != counts:
            raise ValueError(f"Different stress paths: {reference} vs {counts}")
        rates[side].append(rate)
    return reference, rates


def stress(folder: Path, prior: Path, current: Path, games: int) -> None:
    bins = [folder / "before-stress.exe", folder / "after-stress.exe"]
    for lib, binary in zip((prior, current), bins):
        # The driver is shared. Both use the same compiler settings and no Cargo LTO.
        run("rustc", *FLAGS, "--extern", f"riftlab_sim={lib}", ROOT / "src/main.rs", "-o", binary)
    for binary in bins:
        run(binary, str(min(400, games)), capture_output=True)
    counts, rates = balanced_runs(
        games, lambda i: run(bins[i], str(games), capture_output=True, text=True).stdout
    )
    print(f"Each of eight timed batches: {counts}")
    for label, samples in zip(("prior", "current"), rates):
        print(f"{label} decisions/s {samples}, median {median(samples):,.0f}")
    print(f"Median throughput change {median(rates[1]) / median(rates[0]) - 1:+.2%}")


def compare(revision: str, games: int, paired_games: int = 0) -> None:
    if paired_games < 0:
        raise ValueError("Paired stress game count cannot be negative")
    if games < 1:
        raise ValueError("At least one game is required")
    sha = run("git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}",
              capture_output=True, text=True).stdout.strip()
    prefix = run("git", "rev-parse", "--show-prefix",
                 capture_output=True, text=True).stdout.strip().rstrip("/")
    tree = f"{sha}:{prefix}" if prefix else sha
    # No Git checkout or worktree changes. Only compile trusted project code.
    worktree = run("git", "rev-parse", "--show-toplevel", capture_output=True, text=True).stdout.strip()
    packed = run("git", "-C", worktree, "archive", "--format=zip", tree,
                 "src", "catalog.tsv", "pool.tsv", "registrations.tsv", "irelia.txt",
                 capture_output=True).stdout
    target = ROOT / "target"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compare-", dir=target) as tmp:
        folder = Path(tmp)
        with ZipFile(io.BytesIO(packed)) as archive:
            archive.extractall(folder)
        lib = folder / "src" / "lib.rs"
        # Never link two implementations of the same exported C symbols.
        source = lib.read_text(encoding="utf8")
        if source.count("mod ffi;") != 1:
            raise ValueError("Unknown baseline module structure")
        lib.write_text(source.replace("mod ffi;", ""), encoding="utf8")
        prior = folder / "libbefore.rlib"
        current = folder / "libafter.rlib"
        for name, path, out in [("before", lib, prior), ("after", ROOT / "src/lib.rs", current)]:
            run("rustc", *FLAGS, "--crate-name", name, "--crate-type=rlib", path, "-o", out)
        harness = folder / "compare.exe"
        run("rustc", *FLAGS, "--extern", f"before={prior}", "--extern", f"after={current}",
            ROOT / "validation/compare.rs", "-o", harness)
        print(f"Comparing {sha} with working tree", flush=True)
        run(harness, str(games))
        if paired_games:
            stress(folder, prior, current, paired_games)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="291258b", help="Trusted local RiftLab revision")
    parser.add_argument("--games", type=int, default=128)
    parser.add_argument("--paired-games", default=0, type=int,
                        help="Also run eight balanced throughput batches of this size")
    args = parser.parse_args()
    compare(args.revision, args.games, args.paired_games)
