import concurrent.futures
import hashlib
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cycle_registry import Blocked, git, transact, transition, verify_artifact_sha256


class RegistryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.remote = str(pathlib.Path(temp.name) / "origin.git")
        git("init", "--quiet", "--bare", self.remote)
        self.source = git("commit-tree", git("mktree", stdin="", git_dir=self.remote), "-m", "fixture baseline", git_dir=self.remote)
        git("update-ref", "refs/heads/main", self.source, git_dir=self.remote)

    def call(self, command, owner="slot", gen=1, value="", ttl=600):
        return transact(self.remote, command, owner, gen, self.source, value, ttl=ttl)

    def test_ten_contenders(self):
        def acquire(i):
            try:
                return self.call("acquire", str(i))["owner"]
            except (Blocked, subprocess.CalledProcessError):
                return None

        with concurrent.futures.ThreadPoolExecutor(10) as pool:
            winners = [owner for owner in pool.map(acquire, range(10)) if owner is not None]
        self.assertEqual(winners, [self.call("inspect")["owner"]])

    def test_recover_and_fence(self):
        with patch("cycle_registry.time.time", return_value=100):
            initial = self.call("acquire")
            self.call("checkpoint", value="tested")
        resumed = self.call("acquire", owner="next")
        self.assertEqual((resumed["cycle"], resumed["checkpoint"]), (initial["cycle"], "tested"))
        with self.assertRaises(Blocked):
            self.call("complete")
        self.call("complete", "next", 2)

    def test_crash_after_external_effect(self):
        effect = pathlib.Path(self.remote).parent / "receipt"
        worker = """
import os, pathlib, sys
from unittest.mock import patch
from cycle_registry import transact
remote, source, effect = sys.argv[1:]
with patch('cycle_registry.time.time', return_value=100):
    transact(remote, 'acquire', 'slot', 0, source)
    transact(remote, 'reserve', 'slot', 1, source, 'model-1')
    pathlib.Path(effect).write_text('executed')
    os._exit(23)
"""
        child = subprocess.run([sys.executable, "-c", worker, self.remote, self.source, str(effect)],
                               cwd=pathlib.Path(__file__).resolve().parent)
        self.assertEqual(child.returncode, 23)
        self.assertEqual(effect.read_text(), "executed")
        with self.assertRaisesRegex(Blocked, "unresolved"):
            self.call("acquire", "next")
        self.assertEqual(self.call("inspect")["pending"], "model-1")

    def test_repository_isolation(self):
        sibling = str(pathlib.Path(self.remote).parent / "sibling.git")
        git("clone", "--bare", self.remote, sibling)
        self.call("acquire")
        self.call("stop")
        transact(sibling, "acquire", "slot", 0, self.source)
        self.assertEqual(transact(sibling, "complete", "slot", 1, self.source)["phase"], "complete")
        self.assertEqual(self.call("inspect")["phase"], "blocked")

    def test_recorded_effect_and_source_conflict(self):
        self.call("acquire")
        for key in ("pr", "model", "artifact"):
            self.call("reserve", value=key)
            self.call("record", value=key + "=receipt")
            with self.assertRaises(Blocked):
                self.call("reserve", value=key)
        before = self.call("inspect")
        with self.assertRaises(Blocked):
            transact(self.remote, "complete", "slot", 1, "wrong")
        self.assertEqual(self.call("inspect"), before)
        self.call("stop")
        with self.assertRaises(Blocked):
            self.call("acquire", "next")

    def test_fail_closed_on_corrupted_state(self):
        with self.assertRaises(Blocked):
            transition(["not-a-dict"], "inspect", "", 0, "", "", 100, 600)
        with self.assertRaises(Blocked):
            transition({"agent": "wrong", "schema": 1}, "inspect", "", 0, "", "", 100, 600)
        with self.assertRaises(Blocked):
            transition({"schema": 1}, "acquire", "slot", 0, self.source, "", 100, 600)

    def test_execution_expiration_blocks_stale_owner(self):
        with patch("cycle_registry.time.time", return_value=100):
            self.call("acquire", ttl=10)
        with patch("cycle_registry.time.time", return_value=110):
            for cmd, val in (("checkpoint", "c1"), ("reserve", "op1"), ("complete", ""), ("stop", "")):
                with self.assertRaisesRegex(Blocked, "inactive lease"):
                    self.call(cmd, value=val)

    def test_release_invalidates_lease_and_blocks_old_owner(self):
        self.call("acquire")
        released = self.call("release")
        self.assertEqual(released["expires"], 0)
        with self.assertRaisesRegex(Blocked, "inactive lease"):
            self.call("checkpoint", value="after-release")
        resumed = self.call("acquire", owner="next")
        self.assertEqual(resumed["generation"], 2)

    def test_ttl_bounds_and_whitespace_evidence_rejected(self):
        for bad_ttl in (0, -5, 3601, True):
            with self.assertRaises(Blocked):
                self.call("acquire", ttl=bad_ttl)
        self.call("acquire")
        self.call("reserve", value="artifact")
        with self.assertRaises(Blocked):
            self.call("record", value="artifact=   ")
        with self.assertRaises(Blocked):
            self.call("checkpoint", value="   ")

    def test_verify_artifact_sha256_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "artifact.bin"
            target.write_bytes(b"ofc-verified-payload")
            expected = hashlib.sha256(b"ofc-verified-payload").hexdigest()
            self.assertEqual(verify_artifact_sha256(target, expected), expected)
            with self.assertRaises(Blocked):
                verify_artifact_sha256(target, "0" * 64)
            with self.assertRaises(Blocked):
                verify_artifact_sha256(pathlib.Path(tmp) / "missing.bin", expected)


if __name__ == "__main__":
    unittest.main()
