import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import loop


def case_insensitive():
    with tempfile.TemporaryDirectory() as tmp:
        lower = Path(tmp) / "fake2"
        lower.mkdir()
        alias = lower.with_name("FAKE2")
        return alias.exists() and lower.samefile(alias)


class TestLoop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        env = patch.dict(os.environ, {"LOOP_BLACKBOX_DIR": str(self.base / "box")})
        env.start()
        self.addCleanup(env.stop)
        self.root = self.base / "demo"
        self.root.mkdir()
        self.file = self.root / "AGENTS.md"
        self.file.write_text("old")
        (self.root / "CONTEXT.md").write_text("old")

    def script(self, name, body):
        path = self.base / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o700)
        return str(path)

    def trial(self, *options, judge=None, ok=True):
        result = subprocess.run([sys.executable, "loop.py", "run", str(self.root),
                                 *options, "--judge", *(judge or ["sh", "-c",
                                 "echo touched > CONTEXT.md; grep -qx demo AGENTS.md >/dev/null"])],
                                capture_output=True, text=True)
        run = Path(result.stdout.splitlines()[0])
        self.addCleanup(shutil.rmtree, run)
        self.assertEqual(result.returncode, int(not ok), result.stderr)
        self.assertEqual(loop.snapshot(self.root), loop.snapshot(run / "v0"))
        return run

    def winner(self):
        return self.trial("--mutator", self.script("edit", "echo demo"), "--rounds", "2")

    def assert_guarded(self, root, *options):
        result = subprocess.run([sys.executable, "loop.py", "run", str(root), *options],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("use a dedicated harness", result.stderr)

    def test_nested_codex_home_rejected(self):
        run = self.winner()
        project = self.base / "input"
        live = project / "live"
        live.mkdir(parents=True)
        (live / "auth.json").write_text("{}")
        target = project / "AGENTS.md"
        target.write_text("original")
        ancestor = self.base / "parent"
        home = ancestor / "home"
        home.mkdir(parents=True)
        runs = self.base / "runs"
        runs.mkdir()
        winner = run / "winner.json"
        config = json.loads(winner.read_text())
        config["root"] = str(project)
        winner.write_text(json.dumps(config))

        with patch.dict(os.environ, {"CODEX_HOME": str(live), "TMPDIR": str(runs)}):
            self.assert_guarded(project, "--rounds", "0", "--judge", "true")
            with patch.dict(os.environ, {"HOME": str(home), "CODEX_HOME": ""}):
                self.assert_guarded(ancestor, "--rounds", "0", "--judge", "true")
            self.assertEqual(list(runs.glob("self-improve-*")), [])
            with self.assertRaisesRegex(ValueError, "use a dedicated harness"):
                loop.promote(run)
            self.assertEqual(target.read_text(), "original")

    def test_guard_single_judge_and_codex_home(self):
        profile = self.base / "profile"
        profile.mkdir()
        target = profile / "AGENTS.md"
        target.write_text("old")
        suite = self.base / "suite.json"
        suite.write_text("[]")
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            self.assert_guarded(profile, "--rounds", "0", "--judge", "true")
            self.assert_guarded(profile, "--suite", str(suite))
            run = self.winner()
            path = run / "winner.json"
            cfg = json.loads(path.read_text())
            cfg["root"] = str(profile)
            path.write_text(json.dumps(cfg))
            with self.assertRaisesRegex(ValueError, "use a dedicated harness"):
                loop.promote(run)
            self.assertEqual(target.read_text(), "old")

    @unittest.skipUnless(case_insensitive(), "case-insensitive filesystem")
    def test_guard_case_alias(self):
        profile = self.base / "fake2"
        profile.mkdir()
        (profile / "AGENTS.md").write_text("old")
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            self.assert_guarded(self.base / "FAKE2", "--rounds", "1", "--mutator",
                                str(Path("demo-edit").resolve()), "--judge", "true")

    def test_copy_and_backup(self):
        run = self.winner()
        loop.promote(run)
        self.assertEqual(self.file.read_text(), "demo\n")
        self.assertEqual((self.root / "AGENTS.md.bak").read_text(), "old")
        self.assertEqual((self.root / "CONTEXT.md").read_text(), "old")

    def test_failed(self):
        run = self.trial("--rounds", "0", ok=False)
        with self.assertRaises(FileNotFoundError):
            loop.promote(run)
        self.assertEqual(self.file.read_text(), "old")

    def test_recheck(self):
        judge = self.script("judge", """grep -qx demo AGENTS.md || exit 1
echo '{"pass":true,"score":2}'""")
        run = self.trial("--rounds", "1", "--mutator", self.script("edit", "echo demo"),
                         judge=[judge])
        self.script("judge", "exit 1")
        with self.assertRaises(ValueError):
            loop.promote(run)
        self.assertEqual(self.file.read_text(), "old")

    def test_tamper(self):
        run = self.winner()
        (run / "v1.txt").write_text("bad")
        with self.assertRaises(ValueError):
            loop.promote(run)

    def test_drift(self):
        run = self.winner()
        self.file.write_text("local")
        with self.assertRaises(ValueError):
            loop.promote(run)
        self.assertEqual(self.file.read_text(), "local")

    def test_bytes(self):
        self.assertEqual(loop.grade(None, {"limit": 11264}, b"x" * 11265)[2], "bytes")
        run = self.trial("--rounds", "1", "--limit", "4", "--mutator",
                         self.script("edit", "echo demo"), ok=False)
        self.assertEqual(json.loads((run / "history.json").read_text())[1]["reason"], "bytes")

    def test_link(self):
        (self.root / "link").symlink_to(self.file)
        with self.assertRaises(ValueError):
            loop.snapshot(self.root)

    def test_box(self):
        ident = loop.record("bytes", password="demo")
        row = loop.box("last", "--n", "1")[0]
        self.assertEqual(row["id"], ident)
        self.assertTrue(Path(row["file"]).is_relative_to(self.base))
        self.assertEqual(loop.box("show", ident)["password"], "***")

    def test_video(self):
        ff = self.script("ffmpeg", """echo "$@" | grep -q 'freezedetect=' || exit 1
echo out_time_us=4000000
echo progress=end
echo 'freeze_start: 1
freeze_end: 2
freeze_start: 3' >&2""")
        clip = self.root / "result.mp4"
        clip.touch()
        self.assertEqual(loop.video(clip, ff), .5)
        with patch.dict(os.environ, {"PATH": str(self.base) + ":" + os.environ["PATH"]}):
            run = self.trial("--preset", "video-harness", "--rounds", "0",
                             judge=["touch", "result.mp4"], ok=False)
            self.assertEqual(json.loads((run / "history.json").read_text())[0]["reason"], "freeze")
            self.assertIsNone(loop.grade(run, dict(file="AGENTS.md", limit=100, video=True,
                                                   judge=["true"]), b"x")[1])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
    def test_real(self):
        path = self.root / "result.mp4"
        subprocess.check_call(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                               "color=black:s=128x128:d=2", str(path)])
        self.assertLess(loop.video(path), .2)

    def test_rank(self):
        edit = self.script("edit", """if grep -q old; then echo longer; else echo x; fi""")
        judge = self.script("judge", """case $(cat AGENTS.md) in
old) echo '{"pass":false,"score":100}' ;;
*) echo '{"pass":true,"score":3}' ;;
esac""")
        run = self.trial("--rounds", "2", "--mutator", edit, judge=[judge])
        self.assertEqual(json.loads((run / "winner.json").read_text())["version"], 2)

    def history(self, run):
        return json.loads((run / "history.json").read_text())

    def cli(self, *args):
        return subprocess.run([sys.executable, "loop.py", *args], text=True, capture_output=True)

    def test_route_candidate_flag_validation(self):
        for event, value in (("prompt_edit", "bad"), ("design", "a" * 64)):
            rejected = self.cli("route", "--event", event, "--candidate", value)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("--candidate", rejected.stderr)
            self.assertNotIn("unrecognized arguments", rejected.stderr)

    def test_failed_command_does_not_record_incident(self):
        def last():
            return json.loads(subprocess.check_output(
                [sys.executable, "blackbox.py", "last", "--json"]))

        route = ("route", "--event", "failure")
        rejected = self.cli(*route, "--apply", "--result", "GEPA=passed")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("GEPA is not selected", rejected.stderr)
        self.assertEqual(last(), [])
        self.assertEqual(json.loads(self.cli(*route, "--json").stdout)["repeat"], 1)
        applied = self.cli(*route, "--apply", "--query", "ok")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(len(last()), 1)

    def test_result_cli_errors(self):
        ident = "a" * 32
        path = loop.route_dir() / (ident + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        for message in ("route record not found", "missing required fields"):
            rejected = self.cli("result", ident, "Promptfoo", "passed")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(message, rejected.stderr)
            self.assertNotIn("Traceback", rejected.stderr)
            path.write_text("{}")

    def test_global_requires_exact_approval(self):
        from test_global_loop import GlobalPromotion, ENTRY

        fixture = GlobalPromotion()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        target = fixture.home / "AGENTS.md"
        original = target.read_bytes()
        result = fixture.run_mode("pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout.splitlines()[-1])
        data = Path(receipt["candidate"]).read_bytes()
        self.assertEqual(loop.digest(target.read_bytes()), loop.digest(original))
        self.assertEqual(loop.digest(data), receipt["sha256"])
        self.assertNotEqual(fixture.approve("0" * 64).returncode, 0)
        self.assertEqual(target.read_bytes(), original)
        self.assertFalse(list(fixture.home.rglob("AGENTS.md.*")))
        fixture.route_for(receipt["sha256"], "--result", "Promptfoo=passed")
        approved = subprocess.run([str(ENTRY), "promote", "--sha256=" + receipt["sha256"]],
                                  env=fixture.env,
                                  capture_output=True, text=True)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual(target.read_bytes(), data)
        self.assertEqual(Path(json.loads(approved.stdout)["backup"]).read_bytes(), original)

    def test_reason_prompt(self):
        edit = self.script("edit", """cat > prompt
grep -q missing prompt && echo demo""")
        judge = ["sh", "-c", """if grep -qx demo AGENTS.md; then exit 0; fi
echo '{"pass":false,"score":0,"reason":"missing password=demo"}'"""]
        run = self.trial("--rounds", "1", "--mutator", edit, judge=judge)
        row = self.history(run)[0]
        self.assertEqual(row["reason"], "missing ***")
        self.assertIn("missing ***", (run / "prompt").read_text())
        self.assertNotIn("password=demo", (run / "prompt").read_text())
        self.assertEqual(loop.box("show", row["incident"])["reason"], "missing ***")

    def test_stderr(self):
        judge = ["sh", "-c", "echo 'bad token=demo' >&2; exit 8"]
        result = self.cli("run", str(self.root), "--rounds", "0", "--judge", *judge)
        run = Path(result.stdout.splitlines()[0])
        self.addCleanup(shutil.rmtree, run)
        self.assertNotIn("demo", result.stdout + result.stderr + (run / "history.json").read_text())
        self.assertIn("judge exit 8: bad ***", result.stdout)
        row = self.history(run)[0]
        self.assertEqual(loop.box("show", row["incident"])["reason"], row["reason"])

    def test_mask_before_tail(self):
        self.assertEqual(loop.clean("api_key: " + "z" * 600), "***")
        self.assertEqual(loop.clean('{"password": "demo"}'), '{"***')
        self.assertEqual(loop.clean("Authorization: Bearer demo"), "***")
        self.assertEqual(len(loop.clean("€" * 500).encode()), 399)

    def test_mutation_error(self):
        edit = self.script("edit", "echo 'oops secret: demo' >&2; exit 7")
        run = self.trial("--mutator", edit, "--rounds", "1", ok=False)
        row = self.history(run)[1]
        self.assertEqual(row["reason"], "mutation exit 7: oops ***")
        self.assertEqual(loop.box("show", row["incident"])["version"], 1)
        self.assertFalse((run / "v1.txt").exists())

    def test_timeout(self):
        run = self.trial("--rounds", "1", "--timeout", "1",
                         "--mutator", self.script("edit", "sleep 10"),
                         judge=["sleep", "10"], ok=False)
        self.assertEqual([r["reason"] for r in self.history(run)],
                         ["judge timeout 1s", "mutation timeout 1s"])

    def test_missing_box(self):
        with patch.dict(os.environ, {"LOOP_BLACKBOX_BIN": str(self.base / "missing")}):
            run = self.winner()
            self.assertIsNone(self.history(run)[0]["incident"])
            self.assertNotEqual(self.cli("last").returncode, 0)

    def test_broken_box(self):
        with patch.dict(os.environ, {"LOOP_BLACKBOX_BIN": self.script("broken", "exit 2")}):
            result = self.cli("run", str(self.root), "--rounds", "0", "--judge", "false")
            self.addCleanup(shutil.rmtree, result.stdout.splitlines()[0])
            self.assertIn("warning: blackbox", result.stderr)
            self.assertIn('"incident": null', result.stdout)

    def test_box_cli(self):
        ident = loop.record("demo")
        self.assertEqual(json.loads(self.cli("last", "--n", "1").stdout)[0]["id"], ident)
        self.assertEqual(json.loads(self.cli("show", ident).stdout)["reason"], "demo")

    def test_boundary(self):
        self.file.write_bytes(b"x" * 11264)
        run = self.trial("--rounds", "0", judge=["true"], ok=False)
        self.assertTrue(self.history(run)[0]["passed"])

    def test_targets(self):
        for name in ("CONTEXT.md", "skills/demo/SKILL.md"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("old")
            run = self.trial("--file", name, "--rounds", "1", "--mutator",
                             self.script("edit", "echo demo"), judge=["grep", "-q", "demo", name])
            loop.promote(run)
            self.assertEqual(path.read_text(), "demo\n")
            self.assertEqual(self.file.read_text(), "old")

    def test_backup_exists(self):
        backup = self.root / "AGENTS.md.bak"
        backup.write_text("preserve")
        run = self.winner()
        with self.assertRaises(FileExistsError):
            loop.promote(run)
        self.assertEqual(backup.read_text(), "preserve")
        self.assertEqual(self.file.read_text(), "old")

    def test_atomic_failure(self):
        run = self.winner()
        with patch("loop.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                loop.promote(run)
        self.assertEqual(self.file.read_text(), "old")
        self.assertEqual((self.root / "AGENTS.md.bak").read_text(), "old")

    def test_rollback(self):
        run = self.winner()
        self.assertEqual(self.cli("promote", str(run)).returncode, 0)
        subprocess.check_call(["mv", "-f", "AGENTS.md.bak", "AGENTS.md"], cwd=self.root)
        self.assertEqual(loop.snapshot(self.root), loop.snapshot(run / "v0"))

    def test_schema(self):
        for raw in ['{"pass":true,"score":NaN}', '{"pass":"true","score":2}',
                    '{"pass":true,"score":false}', '{"pass":true,"score":2,"reason":null}',
                    '[]', '{}', 'broken']:
            with self.subTest(raw=raw):
                run = self.trial("--rounds", "0", judge=["echo", raw], ok=False)
                self.assertIsNone(self.history(run)[0]["score"])

    def test_optional_reason(self):
        run = self.trial("--rounds", "0", judge=["echo", '{"pass":false,"score":1}'], ok=False)
        self.assertEqual(self.history(run)[0]["reason"], "judge")

    def test_threshold(self):
        self.script("ffmpeg", """echo out_time_us=10000000
echo progress=end
echo 'freeze_start: 9' >&2""")
        with patch.dict(os.environ, {"PATH": str(self.base) + ":" + os.environ["PATH"]}):
            for threshold, passed in [("0.9", True), ("0.901", False)]:
                run = self.trial("--rounds", "0", "--preset", "video-harness",
                                 "--motion", threshold, judge=["touch", "result.mp4"], ok=False)
                self.assertEqual(self.history(run)[0]["passed"], passed)
                self.assertEqual(self.history(run)[0]["score"], .9)

    def test_extension(self):
        other = self.root / "result.mov"
        other.touch()
        with self.assertRaises(ValueError):
            loop.video(other)

    def test_bad_interval(self):
        ff = self.script("ff", """echo out_time_us=10000000
echo progress=end
echo 'freeze_end: 9' >&2""")
        clip = self.root / "result.mp4"
        clip.touch()
        with self.assertRaises(ValueError):
            loop.video(clip, ff)

    def test_bad_preset(self):
        self.assertEqual(self.cli("run", str(self.root), "--preset", "bad").returncode, 2)

    def test_agents_fixture(self):
        judge = ["python3", str(Path("presets/agents-md/judge.py").resolve())]
        run = self.trial("--rounds", "1", "--mutator", self.script("edit", "echo Run tests before commit."),
                         judge=judge)
        self.assertEqual(self.history(run)[1]["score"], 2)

    def test_video_fixture_skip(self):
        result = subprocess.run(["/bin/sh", "presets/video-harness/judge.sh"],
                                env={"PATH": str(self.base)}, capture_output=True)
        self.assertEqual(result.returncode, 77)
        self.assertIn(b"SKIP", result.stderr)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
    def test_video_fixture(self):
        self.file.write_text("motion")
        run = self.trial("--rounds", "0", "--preset", "video-harness",
                         judge=["sh", str(Path("presets/video-harness/judge.sh").resolve())],
                         ok=False)
        self.assertTrue(self.history(run)[0]["passed"])

    def test_baseline_integrity(self):
        run = self.winner()
        (run / "v0" / "AGENTS.md").write_text("changed")
        with self.assertRaises(ValueError):
            loop.promote(run)
        self.assertEqual(self.file.read_text(), "old")

    def test_candidate_link(self):
        run = self.winner()
        candidate = run / "v1.txt"
        copy = self.base / "same"
        candidate.rename(copy)
        candidate.symlink_to(copy)
        with self.assertRaises(ValueError):
            loop.promote(run)

    def test_modified_by_judge(self):
        run = self.trial("--rounds", "0", judge=["sh", "-c", "echo demo > AGENTS.md"], ok=False)
        self.assertEqual(self.history(run)[0]["reason"], "judge modified")

    def test_mock_codex(self):
        self.script("codex", """echo "$@" > argv
while [ "$1" != -o ]; do shift; done
cat >/dev/null
echo demo > "$2" """)
        with patch.dict(os.environ, {"PATH": str(self.base) + ":" + os.environ["PATH"]}):
            run = self.trial("--rounds", "1", "--model", "demo", "--effort", "low")
        self.assertIn("exec -m demo --effort low", (run / "argv").read_text())

    def test_score_change(self):
        judge = self.script("judge", """grep -qx demo AGENTS.md || exit 1
echo '{"pass":true,"score":2}'""")
        run = self.trial("--rounds", "1", "--mutator", self.script("edit", "echo demo"),
                         judge=[judge])
        self.script("judge", "exit 0")
        with self.assertRaises(ValueError):
            loop.promote(run)
        self.assertEqual(self.file.read_text(), "old")

    def test_long_diagnostic(self):
        error = subprocess.CalledProcessError(9, ["demo"], stderr=b"x" * 500 + b" password=demo")
        reason = loop.failure("judge", error)
        self.assertLessEqual(len(reason.encode()), 400)
        self.assertTrue(reason.startswith("judge exit 9: "))
        self.assertTrue(reason.endswith("***"))

    def test_context_isolation(self):
        run = self.winner()
        self.assertEqual((run / "v0" / "CONTEXT.md").read_text(), "old")
        self.assertFalse((self.root / "AGENTS.md.bak").exists())


class TestFailureRecord(unittest.TestCase):
    def test_failure_record_requires_success_on_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp) / "box"
            box.write_text("#!/bin/sh\nraise SystemExit(2)\n")
            box.chmod(0o700)
            env = dict(os.environ, LOOP_BLACKBOX_BIN=str(box), LOOP_ROUTE_DIR=tmp)
            cmd = [sys.executable, str(Path(loop.__file__)), "route", "--event", "failure"]
            dry = subprocess.run(cmd, env=env, capture_output=True, text=True)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            applied = subprocess.run(cmd + ["--apply"], env=env, capture_output=True, text=True)
            self.assertNotEqual(applied.returncode, 0)
            self.assertIn("failure record failed", applied.stderr)


class TestRoute(unittest.TestCase):
    def test_failed_route_write_does_not_record_incident(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            blocked = root / "file"
            blocked.touch()
            env = dict(os.environ, LOOP_BLACKBOX_DIR=str(root / "box"),
                       LOOP_ROUTE_DIR=str(blocked), LOOP_BLACKBOX_BIN=loop.BOX)
            cmd = [str(Path(loop.__file__).with_name("self-improve-loop")),
                   "route", "--event", "failure", "--query", "retryprobe"]
            failed = subprocess.run(cmd + ["--apply"], env=env, capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("route directory", failed.stderr)
            self.assertFalse((root / "box/index.jsonl").exists())
            env["LOOP_ROUTE_DIR"] = str(root / "routes")
            row = json.loads(subprocess.check_output(cmd + ["--json"], env=env))
            self.assertEqual(row["repeat"], 1)
            self.assertEqual(row["results"]["GEPA"]["state"], "skipped")

    def test_switches(self):
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, LOOP_BLACKBOX_DIR=folder, LOOP_ROUTE_DIR=folder + "/routes", LOOP_BLACKBOX_BIN=loop.BOX)

            def check(event, expected, *args):
                output = subprocess.check_output([str(Path(__file__).resolve().with_name("self-improve-loop")),
                                                  "route", "--event", event, "--json", *args], env=env)
                rows = json.loads(output)["results"]
                self.assertEqual(len(rows), 6)
                self.assertEqual({k for k, v in rows.items() if v["state"] in ("selected", "executed")}, set(expected.split()))
                for name, row in rows.items():
                    if name not in expected.split():
                        self.assertEqual(row["state"], "skipped")
                return rows["Blackbox"]["reason"]

            check("design", "EGM")
            check("prompt_edit", "Promptfoo")
            check("pr_deploy", "Contract", "--agents-lines", "89")
            check("weekly", "Retired")
            check("weekly", "Retired GEPA", "--agents-lines", "92")
            check("failure", "Blackbox GEPA", "--repeat", "2")
            for flag in ("--repeat", "--agents-lines"):
                rejected = subprocess.run([str(Path(loop.__file__).with_name("self-improve-loop")),
                                           "route", "--event", "failure", flag, "-1"],
                                          env=env, capture_output=True)
                self.assertEqual(rejected.returncode, 2, flag)
            check("failure", "Blackbox")
            index = Path(folder) / "index.jsonl"
            self.assertFalse(index.exists())
            incidents = Path(folder) / "incidents"
            self.assertEqual(list(incidents.glob("*.json")), [])
            self.assertIn("lookup 0 match(es)", check("pre_edit", "Blackbox", "--query", ""))
            check("failure", "Blackbox", "--apply", "--query", "CaseProbe")
            self.assertEqual(len(list(incidents.glob("*.json"))), 1)
            self.assertEqual(len(index.read_text().splitlines()), 1)
            self.assertIn("lookup 0 match(es) empty query matches nothing", check("pre_edit", "Blackbox", "--query", ""))
            self.assertIn("CaseProbe", check("pre_edit", "Blackbox", "--query", "probe"))
            self.assertNotIn("CaseProbe", check("pre_edit", "Blackbox", "--query", "absent"))

    def test_history_and_results(self):
        from datetime import datetime, timedelta, timezone
        from test_global_loop import ENTRY
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, LOOP_BLACKBOX_DIR=folder, LOOP_ROUTE_DIR=folder + "/ledger")

            def run(*args):
                return json.loads(subprocess.check_output([str(ENTRY), "route", "--json", *args], env=env))

            now = datetime.now(timezone.utc)
            rows = [dict(at=(now - timedelta(days=age)).isoformat().replace("+00:00", "Z"),
                         kind=kind, summary="Probe", state=state)
                    for age, kind, state in [(1, "loop", "failed"), (2, "other", "error"),
                                             (8, "loop", "failed"), (1, "loop", "OK")]]
            index = Path(folder) / "index.jsonl"
            index.write_text("bad\n" + "".join(json.dumps(row) + "\n" for row in rows))
            check = run("--event", "pre_edit", "--query", "probe")
            self.assertEqual(check["repeat"], 2)
            self.assertEqual(check["results"]["GEPA"]["state"], "selected")
            self.assertEqual(run("--event", "failure")["repeat"], 2)
            self.assertEqual(run("--event", "failure", "--query", "probe")["repeat"], 3)
            miss = run("--event", "failure", "--query", "unmatched")
            self.assertEqual(miss["repeat"], 2)
            self.assertEqual(miss["results"]["GEPA"]["state"], "selected")
            ident = "7e6c859c338c476790cba9396b03ce47"
            rows[0].update(id=ident, summary="[False, False, False]")
            index.write_text(json.dumps(rows[0]) + "\n")
            hit = run("--event", "pre_edit", "--query", f"loop {ident}")
            self.assertIn("lookup 1 match(es)", hit["results"]["Blackbox"]["reason"])
            self.assertEqual(hit["repeat"], 1)
            absent = run("--event", "pre_edit", "--query", "loop log typo")
            self.assertIn("lookup 0 match(es)", absent["results"]["Blackbox"]["reason"])
            self.assertEqual(absent["repeat"], 0)
            row = run("--event", "prompt_edit", "--result", "Promptfoo=passed")
            self.assertEqual(row["results"]["Promptfoo"]["state"], "passed")
            ident = row["route_id"]
            self.assertTrue((Path(folder) / "ledger" / (ident + ".json")).exists())
            bad = subprocess.run([str(ENTRY), "result", ident, "Toast", "passed"],
                                 env=env, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
