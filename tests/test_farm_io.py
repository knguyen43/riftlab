import ctypes
from ctypes import wintypes
import errno
import importlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from scripts import farm_io


def denied():
    error = PermissionError(errno.EACCES, "test Windows sharing conflict")
    error.winerror = 5
    return error


class FarmJsonStorageTests(unittest.TestCase):
    def test_transient_sharing_conflict_retries_complete_json_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"summary.json"
            path.write_text('{"old":true}')
            replace = os.replace
            calls = []
            def busy_then_publish(source, target):
                calls.append(1)
                self.assertEqual(json.loads(path.read_text()), {"old":True})
                if len(calls) <= 2:
                    raise denied()
                return replace(source,target)
            with patch.object(farm_io.os,"replace",side_effect=busy_then_publish):
                farm_io.atomic_json(path,{"new":42},retry_seconds=1)
            self.assertEqual(json.loads(path.read_text()),{"new":42})
            self.assertEqual(len(calls),3)
            self.assertEqual(list(Path(tmp).glob("*.tmp")),[])

    def test_optional_progress_failure_keeps_previous_json_then_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"farm/progress.json"
            path.parent.mkdir()
            path.write_text('{"games":2}')
            with patch.object(farm_io.os,"replace",side_effect=denied()), self.assertLogs("riftlab.farm",level="WARNING") as seen:
                farm_io.atomic_json(path,{"games":3},retry_seconds=0)
                farm_io.atomic_json(path,{"games":4},retry_seconds=0)
            self.assertEqual(len(seen.output),1)
            self.assertIn("training continues",seen.output[0])
            self.assertEqual(json.loads(path.read_text()),{"games":2})
            farm_io.atomic_json(path,{"games":5})
            self.assertEqual(json.loads(path.read_text()),{"games":5})
            self.assertEqual(list(path.parent.glob("*.tmp")),[])

    def test_persistent_critical_error_is_raised_and_nonsharing_errors_do_not_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"summary.json"
            path.write_text('{"checkpoint":29}')
            with patch.object(farm_io.os,"replace",side_effect=denied()):
                with self.assertRaises(PermissionError):
                    farm_io.atomic_json(path,{"checkpoint":30},retry_seconds=0)
            self.assertEqual(json.loads(path.read_text()),{"checkpoint":29})
            with patch.object(farm_io.os,"replace",side_effect=OSError(errno.ENOSPC,"disk full")) as replace:
                with self.assertRaises(OSError):
                    farm_io.atomic_json(path,{"checkpoint":30})
                self.assertEqual(replace.call_count,1)

    def test_serialization_errors_always_raise_even_for_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                farm_io.atomic_json(Path(tmp)/"farm/progress.json",{"invalid":float("nan")})

    @unittest.skipUnless(os.name=="nt","Windows sharing semantics")
    def test_real_windows_reader_without_delete_sharing_can_close_during_retry(self):
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                                    wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
        kernel.CreateFileW.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        kernel.CloseHandle.restype=wintypes.BOOL
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"summary.json"
            path.write_text('{"old":true}')
            handle=kernel.CreateFileW(str(path),0x80000000,0x1|0x2,None,3,0x80,None)
            self.assertNotEqual(handle,ctypes.c_void_p(-1).value)
            closed=threading.Event()
            def release():
                time.sleep(.12)
                kernel.CloseHandle(handle)
                closed.set()
            thread=threading.Thread(target=release)
            thread.start()
            try:
                farm_io.atomic_json(path,{"new":True},retry_seconds=2)
                self.assertTrue(closed.is_set())
                self.assertEqual(json.loads(path.read_text()),{"new":True})
            finally:
                thread.join(3)

    def test_install_patches_loaded_aliases_and_preserves_provenance(self):
        from riftbound_zero import game
        from riftlab_farm.provenance import provenance_for
        modules=[importlib.import_module(n) for n in ("riftbound_zero.train","riftlab_farm.train","riftlab_farm.pool","riftlab_farm.remote")]
        originals={m:m._atomic_json for m in modules}
        before=provenance_for(game,{"record_trace":False,"max_turns":200})
        try:
            with tempfile.TemporaryDirectory() as tmp:
                farm_io.install(tmp)
                self.assertTrue(all(m._atomic_json is farm_io.atomic_json for m in modules))
                self.assertTrue((Path(tmp)/"farm/io-runtime.json").exists())
                self.assertEqual(before,provenance_for(game,{"record_trace":False,"max_turns":200}))
        finally:
            for module,writer in originals.items():
                module._atomic_json=writer

    def test_persistent_progress_lock_does_not_abort_training_or_checkpoint_commit(self):
        import sys
        sys.path.insert(0,str(Path(__file__).parent))
        fixture=importlib.import_module("farm_fixture")
        from riftbound_zero.train import TrainingConfig
        from riftlab_farm.train import train_run
        modules=[importlib.import_module(n) for n in ("riftbound_zero.train","riftlab_farm.train","riftlab_farm.pool","riftlab_farm.remote")]
        originals={m:m._atomic_json for m in modules}
        actual_replace=farm_io._replace_with_retry
        def progress_locked(source,target,timeout):
            if Path(target).name=="progress.json":
                raise denied()
            return actual_replace(source,target,timeout)
        cfg=TrainingConfig(games=2,simulations=2,evaluate_games=2,evaluate_previous_games=2,
                           evaluate_simulations=2,max_decisions=20,train_steps=1,hidden=8,blocks=0,
                           time_limit=120,seed=23,iterations=1)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                farm_io.install()
                with patch.object(farm_io,"_replace_with_retry",side_effect=progress_locked), self.assertLogs("riftlab.farm",level="WARNING"):
                    result=train_run(tmp,cfg,engine_module=fixture,workers=2,progress=lambda *a,**k:None)
                self.assertEqual(result["status"],"complete")
                self.assertEqual(result["latest_iteration"],1)
                self.assertTrue((Path(tmp)/"models/iter_0001.pt").is_file())
                self.assertEqual(result["metrics"][0]["selfplay"]["completed"],2)
        finally:
            for module,writer in originals.items():
                module._atomic_json=writer


if __name__=="__main__":
    unittest.main()
