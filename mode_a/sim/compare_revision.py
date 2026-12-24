"""Compare the supplied mirror against a trusted local Git revision, offline."""
from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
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


def compare(revision: str, games: int) -> None:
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="291258b", help="Trusted local RiftLab revision")
    parser.add_argument("--games", type=int, default=128)
    args = parser.parse_args()
    compare(args.revision, args.games)
