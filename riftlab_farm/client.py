"""Remote PC client: download fixed weights, play locally, upload checked records."""
from concurrent.futures import wait, FIRST_COMPLETED
import importlib
import io
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile

from .pool import SelfPlayPool, _play, file_hash
from .provenance import provenance_for
from .remote import FILES, MAX_UPLOAD, PROTOCOL


class FarmWorker:
    def __init__(self, url, token, name, cache, workers=2, threads=1,
                 allowed_modules=("riftbound_zero.game",), log=print):
        parsed = urlsplit(url)
        if parsed.scheme not in {"http","https"} or not parsed.netloc or parsed.path not in {"","/"} or parsed.query or parsed.fragment:
            raise ValueError("Coordinator must be an http(s) origin without a path or query")
        self.url, self.token, self.name = url.rstrip("/"), token.strip(), name
        self.cache = Path(cache).resolve()
        self.workers, self.threads, self.allowed_modules, self.log = workers, threads, set(allowed_modules), log
        for folder in ("models","jobs"):
            (self.cache/folder).mkdir(parents=True,exist_ok=True)

    def request(self, path, body=None, binary=False):
        data = body if isinstance(body,bytes) else json.dumps(body).encode() if body is not None else None
        headers={"Authorization":"Bearer "+self.token}
        if data is not None:
            headers["Content-Type"]="application/octet-stream" if isinstance(body,bytes) else "application/json"
        request=Request(self.url+path,data=data,headers=headers)
        with urlopen(request,timeout=30) as response:
            payload=response.read(MAX_UPLOAD+1)
            if len(payload)>MAX_UPLOAD:
                raise ValueError("Coordinator response exceeds size limit")
            return payload if binary else json.loads(payload)

    def prepare(self, job):
        if not re.fullmatch(r"[0-9a-f]{64}",job["job_id"]) or not re.fullmatch(r"[0-9a-f]{32}",job["lease"]):
            raise ValueError("Invalid job or lease identifier")
        if job["engine_module"] not in self.allowed_modules:
            raise ValueError("Coordinator requested an unsupported engine module")
        module=importlib.import_module(job["engine_module"])
        if provenance_for(module,job["game_config"]) != job["provenance"]:
            raise ValueError("PC source or Python/PyTorch/NumPy versions differ from the coordinator")
        digest=job["checkpoint_sha256"]
        if not re.fullmatch(r"[0-9a-f]{64}",digest):
            raise ValueError("Invalid checkpoint hash")
        model=self.cache/"models"/(digest+".pt")
        if not model.exists() or file_hash(model)!=digest:
            payload=self.request(f"/v1/model/{job['job_id']}/{job['lease']}",binary=True)
            import hashlib
            if hashlib.sha256(payload).hexdigest()!=digest:
                raise ValueError("Downloaded model hash differs from the job")
            temporary=model.with_suffix(".tmp")
            temporary.write_bytes(payload)
            temporary.replace(model)
        folder=self.cache/"jobs"/(job["job_id"]+"-"+job["lease"])
        return {**job,"folder":str(folder),"checkpoint":str(model),"deadline":None}

    def result_payload(self, job):
        output=io.BytesIO()
        with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_STORED) as archive:
            for name in FILES:
                archive.write(Path(job["folder"])/name,name)
        payload=output.getvalue()
        if len(payload)>MAX_UPLOAD:
            raise ValueError("Worker result exceeds upload limit")
        return payload

    def release(self, job):
        try:
            self.request("/v1/fail",{"job_id":job["job_id"],"lease":job["lease"]})
        except (HTTPError,URLError,OSError):
            pass

    def cleanup(self, job, active):
        folder=Path(job["folder"]).resolve()
        if not folder.is_relative_to(self.cache/"jobs"):
            raise ValueError("Worker cache path escaped its root")
        for name in FILES:
            path=folder/name
            if path.is_file():
                path.unlink()
        if folder.is_dir():
            folder.rmdir()
        in_use={Path(j["checkpoint"]) for j in active.values()}
        models=sorted((self.cache/"models").glob("*.pt"),key=lambda p:p.stat().st_mtime,reverse=True)
        for path in models[2:]:
            if path not in in_use and path.resolve().is_relative_to(self.cache/"models"):
                path.unlink()

    def run(self, max_jobs=None, stop=None, poll_seconds=2):
        accepted, stale, next_heartbeat = 0,0,0.0
        active={}
        try:
            with SelfPlayPool(self.workers,self.threads) as pool:
                while max_jobs is None or accepted<max_jobs:
                    if stop is not None and stop.is_set():
                        pool.stop.set()
                        break
                    try:
                        while len(active)<self.workers and (max_jobs is None or accepted+len(active)<max_jobs):
                            response=self.request("/v1/claim",{"worker":self.name})
                            if response["protocol"]!=PROTOCOL:
                                raise ValueError("Coordinator protocol is incompatible")
                            leased=response["job"]
                            if leased is None:
                                break
                            try:
                                job=self.prepare(leased)
                            except BaseException:
                                self.release(leased)
                                raise
                            active[pool.executor.submit(_play,job)]=job
                            self.log(f"Playing job {job['game_index']+1} on {self.name}",flush=True)
                        if time.monotonic()>=next_heartbeat:
                            for job in active.values():
                                try:
                                    self.request("/v1/heartbeat",{"job_id":job["job_id"],"lease":job["lease"]})
                                except HTTPError as error:
                                    if error.code!=409:
                                        raise
                            next_heartbeat=time.monotonic()+10
                        done,_=wait(active,timeout=.2,return_when=FIRST_COMPLETED) if active else ([],[])
                        for future in done:
                            job=active[future]
                            try:
                                future.result()
                            except BaseException:
                                self.release(job)
                                raise
                            try:
                                self.request(f"/v1/result/{job['job_id']}/{job['lease']}",self.result_payload(job))
                                accepted+=1
                                self.log(f"Accepted result {accepted} from {self.name}",flush=True)
                            except HTTPError as error:
                                if error.code!=409:
                                    raise
                                stale+=1
                            del active[future]
                            self.cleanup(job,active)
                        if not active:
                            time.sleep(poll_seconds)
                    except HTTPError as error:
                        if error.code in {400,401,403,404}:
                            raise ValueError(f"Coordinator rejected request ({error.code}); check token, matching source and protocol") from error
                        time.sleep(poll_seconds)
                    except (URLError,TimeoutError,ConnectionError):
                        # Completed futures stay in active and their upload is
                        # retried; a reconnect never silently loses a result.
                        time.sleep(poll_seconds)
        finally:
            for job in active.values():
                self.release(job)
        return {"accepted":accepted,"stale":stale}
