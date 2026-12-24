RIFT LAB - REMOTE CPU WORKER
Prepared for engine @@ENGINE_VERSION@@; run irelia-farm-006.
Trainer LAN IPv4: 10.0.0.121 (Ethernet 3).
Worker coordinator URL: http://10.0.0.121:5176

WHAT THIS DOES
The trainer PC owns saved models, optimization and evaluation. Each worker PC
downloads the current fixed model, plays self-play games on its own CPU, and
uploads the results. The trainer replays each returned game before accepting it.
No ChatGPT session, API key, GPU or copy of the runs folder is needed on workers.
Preparing these files does not start training. Start the commands below manually.

1. INSTALL ON THE OTHER WINDOWS PC
Use 64-bit Windows with 64-bit Python @@PY_VERSION@@ and Git for Windows.
Python: https://www.python.org/downloads/release/python-31011/
Choose Windows installer (64-bit) and enable Add python.exe to PATH.
Git: https://git-scm.com/install/windows
Reopen your terminal after installing. Exact Python/library versions are required
to resume this existing run; a different Python patch version will be refused.

Extract riftlab-worker.zip into its own folder, for example C:\RiftLabWorker.
Do not run from inside the ZIP. In PowerShell:

  cd C:\RiftLabWorker
  .\setup-worker.cmd

Command Prompt uses the same commands without the leading .\ on the .cmd name.
If python selects the wrong interpreter, supply its full path, for example:

  .\setup-worker.cmd "C:\Path\To\Python310\python.exe"

Setup creates a private .venv and installs:
  Python @@PY_VERSION@@ (must already be installed)
  NumPy @@NUMPY_VERSION@@
  PyTorch @@TORCH_VERSION@@ (CPU)
It also fetches Gregg's pinned zero-core source. Internet is needed for setup.
No dependency packages or Python/Git installers are bundled in the small ZIP.

2. START THE TRAINER ON KHANG'S MAIN PC
If a local trainer is already running, press Ctrl+C in its terminal first.
Wait for it to stop before starting the remote-enabled coordinator below.
From the existing Rift Lab project, run in PowerShell:

  cd C:\Users\Khang\Documents\ChatGPT\riftlab
  .\start-remote-farm.cmd

This resumes run 006, including its compatible checkpoint and completed cached
games, with four local workers plus remote workers. There is no time cutoff.
It does not reuse the superseded 004/005 checkpoints. Keep this terminal open.
To use only remote PCs for self-play, run instead:

  .\start-remote-farm.cmd --workers 0

Optimization and evaluation still run on this main PC. Use one coordinator only.
If Windows Firewall prompts, allow the trainer's Python on your private network.
The job service uses TCP port 5176. The play-page port 5175 is a separate service.

For another PC on the same home network, use the trainer's Ethernet 3 IPv4:
  10.0.0.121
The worker connects to:
  http://10.0.0.121:5176
If this address changes later, run ipconfig on the trainer and update the worker
command. For a worker outside your home network, use a reachable trusted VPN
address instead. localhost and 127.0.0.1 on a worker refer to that worker.

After the trainer starts, it creates this private file if it does not exist:
  C:\Users\Khang\Documents\ChatGPT\riftlab\runs\irelia-farm-006\farm\token.txt

Copy that FILE privately to C:\RiftLabWorker\token.txt on each trusted worker PC.
Do not paste its contents in chat or publish it. The ZIP deliberately has no token.
The built-in protocol uses HTTP; use a trusted private LAN or VPN rather than
forwarding this service directly to the public internet.

3. START EACH WORKER PC
On the worker PC, in its extracted folder:

  .\start-worker.cmd --coordinator http://10.0.0.121:5176 --workers 2

This starts two worker CPU processes and reads token.txt from this folder.
Alternatively, run .\start-worker.cmd with no arguments and enter 10.0.0.121
when prompted for the trainer address.
If your token file is stored elsewhere, supply its path explicitly:

  .\start-worker.cmd --coordinator http://10.0.0.121:5176 --workers 2 --token-file "C:\RiftLabWorker\token.txt"

The 10.0.0.121 address is for PCs on the same home network.
For more CPU workers, change --workers 2. Start with two and check RAM/CPU use.
Each PC runs its own worker command; use the same ZIP and the same private token.
No wall-clock or accepted-game limit is set by this launcher. Keep terminals open.
Prevent sleep on both trainer and worker PCs while you want them working.

4. CHECK THAT IT IS WORKING
  "Worker ... CPU processes" means the worker started.
  "Playing job ..." means it received a self-play game.
  "Accepted result ..." means the trainer accepted its returned game.
The trainer's completed-game messages show remote_games above zero once remote
results arrive. A new permanent checkpoint is written after optimization and
evaluation finish. Workers can be idle during those central phases.

Run .\check-worker.cmd to check this folder's source hashes, pinned zero-core,
runtime versions and compatibility with the package's intended trainer.
This check does not start a job or contact the coordinator.

5. STOP AND RESUME
Press Ctrl+C in each worker terminal and the trainer terminal to stop them all.
Stopping the trainer alone leaves worker clients waiting/retrying for it.
For a graceful trainer stop after its current iteration, use a second PowerShell
terminal on the trainer PC, from the Rift Lab folder:

  Set-Content runs/irelia-farm-006/STOP stop

Run the same launchers later to resume. The trainer removes the STOP flag when
it handles it. Unfinished remote leases can be retried; committed checkpoints stay.
Do not start a second trainer for the same run.

TROUBLESHOOTING
Setup cannot find Python/Git: install them and reopen the terminal; for Python,
you can pass its full executable path to setup-worker.cmd.
Wrong runtime/source: use the exact required Python version and rerun setup.
Re-extract a new bundle after trainer source changes; do not bypass the checks.
No jobs/no connection: confirm the trainer is running, address/port are correct,
the machines share a reachable LAN/VPN, and the private-network firewall permits
the trainer's Python. No jobs during optimization/evaluation is normal.
Connection test from the worker's PowerShell:
  Test-NetConnection 10.0.0.121 -Port 5176
HTTP 401/403: copy the current token.txt file again; keep the file private.
Low speed: total throughput includes central evaluation/optimization. Adding
workers only parallelizes self-play and can increase memory use.

This package is a CPU worker. It does not configure GPU training or a new model.
Run 006's rules remain experimental; the rules audit is in the main project at
docs/rules-audit.md. Zero-core's MIT notice is in licenses/zero-core-MIT.txt.
