"""Authenticated job leases for trusted PCs on a private LAN.

The coordinator serves fixed checkpoint bytes and accepts only the three named
result files. Uploads are replayed in staging before publication. Expired leases
return to the queue; a late/duplicate attempt cannot overwrite accepted work.
"""
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlsplit
import zipfile

from riftbound_zero.train import _atomic_json
from .pool import file_hash, validate_result

PROTOCOL = 1
MAX_UPLOAD = 128 * 1024 * 1024
FILES = ("record.json", "samples.npz", "result.json")


class StaleLease(ValueError):
    pass


class Broker:
    def __init__(self, staging, lease_seconds=90):
        if lease_seconds <= 0:
            raise ValueError("Lease duration must be positive")
        self.staging = Path(staging).resolve()
        self.staging.mkdir(parents=True, exist_ok=True)
        self.lease_seconds = lease_seconds
        self.lock = threading.RLock()
        self.tasks, self.completed = {}, []
        self.active, self.expired, self.refused = False, 0, 0

    def begin(self, jobs):
        with self.lock:
            self.tasks = {j["job_id"]: {"job": j, "state": "pending"} for j in jobs}
            self.completed = []
            self.active = True

    def _reap(self):
        for task in self.tasks.values():
            if task["state"] == "leased" and time.monotonic() >= task["until"]:
                task["state"] = "pending"
                self.expired += 1

    def claim(self, worker, local=False):
        if not isinstance(worker, str) or not 1 <= len(worker) <= 100:
            raise ValueError("Worker name must contain 1 to 100 characters")
        with self.lock:
            self._reap()
            if not self.active:
                return None
            for task in self.tasks.values():
                if task["state"] == "pending":
                    lease = secrets.token_hex(16)
                    task.update(state="leased", lease=lease, worker=worker, local=local,
                                until=float("inf") if local else time.monotonic()+self.lease_seconds)
                    return {**task["job"], "lease": lease, "worker_name": worker}
            return None

    def _lease(self, ident, lease):
        self._reap()
        task = self.tasks.get(ident)
        if not self.active or not task or task["state"] != "leased" or task.get("lease") != lease:
            raise StaleLease("Job lease expired, was replaced, or is already complete")
        return task

    def heartbeat(self, ident, lease):
        with self.lock:
            task = self._lease(ident, lease)
            if not task["local"]:
                task["until"] = time.monotonic()+self.lease_seconds

    def checkpoint(self, ident, lease):
        with self.lock:
            return Path(self._lease(ident, lease)["job"]["checkpoint"])

    def done_local(self, job):
        with self.lock:
            task = self._lease(job["job_id"], job["lease"])
            task["state"] = "done"
            self.completed.append((task["job"], "local", task["worker"]))

    def failed(self, ident, lease):
        with self.lock:
            self._lease(ident, lease)["state"] = "pending"

    def upload(self, ident, lease, payload):
        with self.lock:
            task = self._lease(ident, lease)
            job = dict(task["job"])
            # An upload is allowed enough time to replay; heartbeats are still
            # checked against this same lease before it can be published.
            task["until"] = time.monotonic() + max(90, self.lease_seconds)
        folder = (self.staging / secrets.token_hex(16)).resolve()
        assert folder.is_relative_to(self.staging)
        folder.mkdir()
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                if len(archive.infolist()) != len(FILES) or set(archive.namelist()) != set(FILES):
                    raise ValueError("Upload must contain exactly the three named result files")
                if sum(f.file_size for f in archive.infolist()) > MAX_UPLOAD:
                    raise ValueError("Expanded upload exceeds the size limit")
                for name in FILES:
                    # No extractall, client-supplied paths, code or pickle.
                    (folder / name).write_bytes(archive.read(name))
            validate_result({**job, "folder": str(folder)})
            with self.lock:
                task = self._lease(ident, lease)
                target = Path(job["folder"])
                target.mkdir(parents=True, exist_ok=True)
                for name in FILES:  # manifest last
                    os.replace(folder / name, target / name)
                task["state"] = "done"
                self.completed.append((job, "remote", task["worker"]))
        except StaleLease:
            raise
        except Exception:
            with self.lock:
                self.refused += 1
                task = self.tasks.get(ident)
                if task and task.get("lease") == lease and task["state"] == "leased":
                    task["state"] = "pending"
            raise
        finally:
            for name in FILES:
                path = folder / name
                if path.is_file():
                    path.unlink()
            folder.rmdir()

    def take_completed(self):
        with self.lock:
            done, self.completed = self.completed, []
            return done

    def end(self):
        with self.lock:
            self.active = False

    def status(self):
        with self.lock:
            self._reap()
            return {"protocol": PROTOCOL, "active": self.active,
                    "jobs": dict(Counter(t["state"] for t in self.tasks.values())),
                    "expired_leases": self.expired, "refused_results": self.refused}


class Coordinator:
    def __init__(self, broker, token_file, host="127.0.0.1", port=5176):
        self.broker = broker
        self.token_file = Path(token_file).resolve()
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.token_file.exists():
            self.token_file.write_text(secrets.token_urlsafe(32)+"\n", encoding="utf-8")
            os.chmod(self.token_file, 0o600)
        self.token = self.token_file.read_text(encoding="utf-8").strip()
        if len(self.token) < 24 or not self.token.isascii():
            raise ValueError("Coordinator token must contain at least 24 ASCII characters")
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data, code=200, content_type="application/json"):
                payload = json.dumps(data).encode() if content_type == "application/json" else data
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)

            def authorized(self):
                header = self.headers.get("Authorization", "")
                if not header.isascii() or not secrets.compare_digest(header, "Bearer "+owner.token):
                    self.reply({"error": "Authentication required"}, 401)
                    return False
                return True

            def do_GET(self):
                if not self.authorized():
                    return
                parts = urlsplit(self.path).path.strip("/").split("/")
                try:
                    if parts == ["v1", "status"]:
                        return self.reply(owner.broker.status())
                    if len(parts) == 4 and parts[:2] == ["v1", "model"]:
                        model = owner.broker.checkpoint(parts[2], parts[3])
                        return self.reply(model.read_bytes(), content_type="application/octet-stream")
                    self.reply({"error": "Unknown endpoint"}, 404)
                except StaleLease as error:
                    self.reply({"error": str(error)}, 409)

            def do_POST(self):
                if not self.authorized():
                    return
                parts = urlsplit(self.path).path.strip("/").split("/")
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= MAX_UPLOAD:
                        raise ValueError("Invalid request length")
                    self.connection.settimeout(30)
                    payload = self.rfile.read(size)
                    if len(payload) != size:
                        raise ValueError("Incomplete upload")
                    if len(parts) == 4 and parts[:2] == ["v1", "result"]:
                        owner.broker.upload(parts[2], parts[3], payload)
                        return self.reply({"accepted": True})
                    body = json.loads(payload)
                    if not isinstance(body, dict):
                        raise ValueError("JSON object required")
                    if parts == ["v1", "claim"]:
                        job = owner.broker.claim(body.get("worker"))
                        if job:
                            job = {k:v for k,v in job.items() if k not in {"folder", "checkpoint", "deadline"}}
                        return self.reply({"protocol": PROTOCOL, "job": job})
                    if parts in (["v1", "heartbeat"], ["v1", "fail"]):
                        action = owner.broker.heartbeat if parts[-1] == "heartbeat" else owner.broker.failed
                        action(body["job_id"], body["lease"])
                        return self.reply({"ok": True})
                    self.reply({"error": "Unknown endpoint"}, 404)
                except StaleLease as error:
                    self.reply({"error": str(error)}, 409)
                except (ValueError, KeyError, OSError, zipfile.BadZipFile, AssertionError) as error:
                    self.reply({"error": str(error)}, 400)

        self.server = ThreadingHTTPServer((host, port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.broker.end()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
