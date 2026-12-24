"""Prompt for a trainer address, then run the existing worker client."""
import argparse
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coordinator",help="Trainer origin, for example http://192.168.1.10:5176")
    parser.add_argument("--token-file",type=Path,default=ROOT/"token.txt")
    parser.add_argument("--workers",type=int,default=2)
    args=parser.parse_args()
    if args.workers<1:
        parser.error("workers must be positive")
    if not args.token_file.is_file():
        parser.error(f"Copy the trainer's private token.txt file to {args.token_file} first. See WORKER-README.txt.")
    address=args.coordinator or input("Trainer LAN/VPN address (for example 192.168.1.10): ").strip()
    if not address:
        parser.error("A trainer address is required")
    if "://" not in address:
        address="http://"+address
    parsed=urlsplit(address)
    if parsed.scheme not in {"http","https"} or not parsed.hostname or parsed.path not in {"","/"} or parsed.query or parsed.fragment:
        parser.error("Use the trainer's address or an http(s) URL without a path, query or fragment")
    try:
        port=parsed.port
    except ValueError as error:
        parser.error(str(error))
    if port is None and parsed.scheme=="http":
        address=parsed._replace(netloc=parsed.netloc+":5176",path="").geturl()
    return subprocess.call([sys.executable,"-u",str(ROOT/"scripts/farm_worker.py"),"--coordinator",address,
        "--token-file",str(args.token_file.resolve()),"--workers",str(args.workers)],cwd=ROOT)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt,EOFError):
        raise SystemExit(130)
