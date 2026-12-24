"""Fetch the audited MIT zero-core revision without modifying an existing checkout."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PIN = "9538e15d1b1239e5ea49570b23e39713dcbd4363"
destination = ROOT / "third_party/zero-core"
if not destination.exists():
    destination.parent.mkdir(exist_ok=True)
    subprocess.run(["git", "clone", "--no-checkout", "https://github.com/greggg230/zero-core.git", str(destination)], check=True)
    subprocess.run(["git", "-C", str(destination), "checkout", "--detach", PIN], check=True)
actual = subprocess.check_output(["git", "-C", str(destination), "rev-parse", "HEAD"], text=True).strip()
if actual != PIN:
    raise SystemExit(f"Existing checkout is {actual}, expected {PIN}. It has been left unchanged.")
if subprocess.check_output(["git", "-C", str(destination), "diff", "--", "python/zero"], text=True):
    raise SystemExit("Existing zero-core source has local changes. It has been left unchanged.")
print(f"zero-core ready: {actual}")
