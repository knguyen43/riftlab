"""Join a Rift Lab coordinator from a trusted remote PC."""
import argparse
import multiprocessing
from pathlib import Path
import socket
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from riftlab_farm.client import FarmWorker
    from scripts.train_headless import run_lock
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coordinator",required=True,help="For example http://192.168.1.10:5176")
    parser.add_argument("--token-file",type=Path,required=True)
    parser.add_argument("--workers",type=int,default=2)
    parser.add_argument("--threads",type=int,default=1)
    parser.add_argument("--name",default=socket.gethostname())
    parser.add_argument("--cache",type=Path,default=ROOT/"worker-cache")
    parser.add_argument("--max-jobs",type=int,help="Optional accepted-game total; omit to keep working")
    args=parser.parse_args()
    if args.workers<1 or args.threads<1 or (args.max_jobs is not None and args.max_jobs<1):
        parser.error("workers, threads and max-jobs must be positive")
    try:
        token=args.token_file.read_text(encoding="utf-8").strip()
        with run_lock(args.cache.resolve()):
            worker=FarmWorker(args.coordinator,token,args.name,args.cache,args.workers,args.threads)
            print(f"Worker {args.name}: {args.workers} CPU processes; Ctrl+C stops.",flush=True)
            worker.run(max_jobs=args.max_jobs)
        return 0
    except KeyboardInterrupt:
        print("\nWorker stopped; unfinished leases return to the coordinator.",flush=True)
        return 130
    except (ValueError,RuntimeError,OSError) as error:
        print(f"Worker stopped: {error}",file=sys.stderr)
        return 1


if __name__=="__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
