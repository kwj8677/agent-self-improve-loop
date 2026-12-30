import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class IncidentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.env = dict(os.environ, LOOP_BLACKBOX_DIR=str(self.base))

    def cli(self, *args, payload=None, success=True):
        result = subprocess.run([sys.executable, "blackbox.py", *args, "--json"],
                                input=json.dumps(payload), capture_output=True,
                                text=True, env=self.env)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr)

    def test_round_trip(self):
        self.assertEqual(self.cli("last"), [])
        for ident in ("first", "second"):
            row = self.cli("record", "--id", ident, "--kind", "build", "--state", "failed",
                           payload={"reason": ident, "code": 9})
            self.assertTrue(row["ok"])
            self.assertEqual(Path(row["file"]).parent, self.base / "incidents")
        self.assertEqual([r["id"] for r in self.cli("last")], ["second", "first"])
        self.assertEqual(self.cli("last", "--n", "1")[0]["summary"], "second")
        self.assertEqual(self.cli("show", "first")["code"], 9)

    def test_redact_before_storage(self):
        row = self.cli("record", payload={"password": "hidden1", "nested": [
            {"api_key": "hidden2", "hostname": "hidden3", "Authorization": "hidden4"}],
            "reason": "https://user:hidden5@example.org\npassword=hidden6"})
        for path in (Path(row["file"]), self.base / "index.jsonl"):
            self.assertNotIn("hidden", path.read_text())
        self.assertEqual(self.cli("show", row["id"])["nested"][0]["api_key"], "***")

    def test_dedupe(self):
        args = ("record", "--dedupe-seconds", "60")
        first = self.cli(*args, payload={"reason": "fixture"})
        self.assertEqual(first["file"], self.cli(*args, payload={"reason": "fixture"})["file"])
        self.cli("record", "--dedupe-seconds", "0", payload={"reason": "fixture"})
        self.assertEqual(len(self.cli("last")), 2)

    def test_missing(self):
        self.cli("show", "absent", success=False)

    def test_invalid_payload(self):
        self.cli("record", payload=[], success=False)
        self.assertEqual(self.cli("last"), [])
