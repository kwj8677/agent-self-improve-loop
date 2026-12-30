from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ENTRY = Path(__file__).resolve().with_name("self-improve-loop")


class GlobalPromotion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "profile"
        self.harness = self.root / "harness"
        self.env = dict(os.environ, CODEX_HOME=str(self.home),
                        LOOP_BLACKBOX_DIR=str(self.root / "box-data"),
                        LOOP_ROUTE_DIR=str(self.root / "routes"))
        self.home.mkdir()
        self.harness.mkdir()
        (self.home / "AGENTS.md").write_text("baseline\n")
        (self.home / "config.toml").write_text("# baseline config\n")
        (self.harness / "AGENTS.md").write_text("project-specific\n")
        (self.harness / "fixture").write_text("unchanged")
        self.checker = self.root / "check.py"
        self.checker.write_text("""import json, os
from pathlib import Path
root=Path(os.environ['TEST_TMP'])
value=Path('AGENTS.md').read_text()
assert Path(os.environ['CODEX_HOME'],'AGENTS.md').read_text()==value
assert Path('harness/AGENTS.md').read_text()=='project-specific\\n'
assert Path('harness/fixture').read_text()=='unchanged'
count=root/'count'
n=int(count.read_text())+1 if count.exists() else 1
count.write_text(str(n))
if os.environ['MODE']=='drift' and n==2:
    (root/'profile'/'config.toml').write_text('# externally changed')
if os.environ['MODE']=='drift':
    assert Path(os.environ['CODEX_HOME'],'config.toml').read_text().startswith('# baseline config')
ok=value.startswith('winner') and (os.environ['MODE']!='recheck' or n<3)
print(json.dumps({'pass':ok,'score':int(ok),'reason':'objective check'}))
""")
        self.suite = self.root / "suite.json"
        self.suite.write_text(json.dumps({"checks":[{"name":"gate","argv":[sys.executable,str(self.checker)]}]}))
        self.edit = self.root / "edit"
        self.edit.write_text("""#!/bin/sh
cat >/dev/null
case "$MODE" in
    long) lines=101 ;;
    long93) lines=93 ;;
    *) lines=1 ;;
esac
awk -v lines="$lines" 'BEGIN {for(i=0;i<lines;i++) print "winner"}'
""")
        self.edit.chmod(0o700)

    def run_mode(self, mode):
        env=dict(self.env, TEST_TMP=str(self.root), MODE=mode,
                 CODEX_HOME=str(self.home))
        result=subprocess.run([str(ENTRY),"global",str(self.harness),"--suite",str(self.suite),
                              "--mutator",str(self.edit),"--rounds","1"],env=env,
                              capture_output=True,text=True)
        if result.stdout.startswith("/"):
            run=Path(result.stdout.splitlines()[0])
            import shutil
            self.addCleanup(shutil.rmtree,run,True)
        return result

    def test_global_harness_containing_home_rejected(self):
        account = self.harness / "account"
        account.mkdir()
        (account / "private.txt").write_text("fixture")
        self.env["HOME"] = str(account)
        result = self.run_mode("pass")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dedicated harness", result.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")
        self.assertFalse(list((self.home / "backups").rglob("AGENTS.md.*")))

    def test_verify_live_rejects_harness_containing_home(self):
        account = self.harness / "account"
        account.mkdir()
        staged = self.run_mode("pass")
        self.assertEqual(staged.returncode, 0, staged.stderr)
        sha = json.loads(staged.stdout.splitlines()[-1])["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        self.env["HOME"] = str(account)
        result = self.approve(sha)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dedicated harness", result.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")

    def add_external_link(self):
        outside = self.root / "outside" / "note.txt"
        outside.parent.mkdir()
        outside.write_text("old")
        skills = self.home / "skills"
        skills.mkdir()
        (skills / "linked").symlink_to(outside)

    def assert_link_rejected(self, result):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")
        self.assertFalse(list(self.home.glob("AGENTS.md.*")))

    def test_external_profile_symlink_rejected_at_stage(self):
        self.add_external_link()
        self.assert_link_rejected(self.run_mode("pass"))

    def test_external_profile_symlink_added_after_stage_denied(self):
        result = self.run_mode("pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        sha = json.loads(result.stdout.splitlines()[-1])["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        self.add_external_link()
        self.assert_link_rejected(self.approve(sha))

    def link_plugins_outside(self):
        plugins = self.home / "plugins"
        external = self.root / "external-plugins"
        plugins.rename(external)
        plugins.symlink_to(external)

    def test_profile_parent_component_symlink_rejected(self):
        cache = self.home / "plugins/cache"
        cache.mkdir(parents=True)
        (cache / "note").write_text("original")
        result = self.run_mode("pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        sha = json.loads(result.stdout.splitlines()[-1])["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        self.link_plugins_outside()
        self.assert_link_rejected(self.approve(sha))
        self.assertFalse(list((self.home / "backups").glob("AGENTS.md.*")))

    def test_profile_parent_component_symlink_rejected_at_stage(self):
        cache = self.home / "plugins/cache"
        cache.mkdir(parents=True)
        (cache / "note").write_text("original")
        self.link_plugins_outside()
        self.assert_link_rejected(self.run_mode("pass"))
        self.assertFalse((self.home / "backups").exists())
        self.assertFalse(list(self.home.rglob("*candidate*")))

    def test_internal_profile_symlink_allowed(self):
        skills = self.home / "skills"
        skills.mkdir()
        (skills / "real.txt").write_text("old")
        (skills / "linked").symlink_to("real.txt")
        result = self.run_mode("pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        sha = json.loads(result.stdout.splitlines()[-1])["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "winner\n")

    def test_recheck_failure_preserves_source_and_backup_count(self):
        result=self.run_mode("recheck")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("recheck",result.stderr)
        self.assertEqual((self.root/"count").read_text(),"3")
        self.assertEqual((self.home/"AGENTS.md").read_text(),"baseline\n")
        self.assertFalse((self.home/"backups").exists())

    def test_profile_drift_blocks_global_backup_and_apply(self):
        result=self.run_mode("drift")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("behavior profile changed",result.stderr)
        self.assertEqual((self.root/"count").read_text(),"3")
        self.assertEqual((self.home/"AGENTS.md").read_text(),"baseline\n")
        self.assertFalse((self.home/"backups").exists())

    def test_over_100_lines_never_installed(self):
        result=self.run_mode("long")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("100 lines",result.stdout)
        self.assertEqual((self.root/"count").read_text(),"1")
        self.assertFalse((self.home/"backups").exists())
        self.assertEqual((self.home/"AGENTS.md").read_text(),"baseline\n")

    def approve(self, sha, *extra):
        return subprocess.run([str(ENTRY), "promote", "--sha256", sha, *extra],
                              env=self.env,
                              capture_output=True, text=True)

    def route(self, *extra):
        return json.loads(subprocess.check_output(
            [str(ENTRY), "route", "--event", "prompt_edit", "--json", *extra], env=self.env))

    def route_for(self, sha, *extra):
        row = self.route("--candidate", sha, *extra)
        self.assertEqual(row["candidate_sha256"], sha)
        return row

    def test_external_expected_file_change_blocks_approval(self):
        expected = self.root / "expected.txt"
        expected.write_text("old")
        with self.checker.open("a") as checker:
            checker.write("import sys\nassert Path(sys.argv[1].split('=', 1)[1]).read_text() == 'old'\n")
        suite = json.loads(self.suite.read_text())
        suite["checks"][0]["argv"].append(f"--expected={expected}")
        self.suite.write_text(json.dumps(suite))
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        expected.write_text("new")
        denied = self.approve(sha)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("suite or checker changed", denied.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")
        self.assertFalse(list((self.home / "backups").rglob("AGENTS.md.*")))
        expected.write_text("old")
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)

    def test_embedded_absolute_input_inside_harness_rejected(self):
        from loop import load_suite
        suite = json.loads(self.suite.read_text())
        suite["checks"][0]["argv"].append(f"--x={self.harness / 'fixture'}")
        self.suite.write_text(json.dumps(suite))
        with self.assertRaisesRegex(ValueError, "use a relative path"):
            load_suite(self.suite, self.harness.resolve(), "AGENTS.md")

    def test_candidate_binding_blocks_other_candidate(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        self.route_for(sha)
        other = json.loads(self.run_mode("long93").stdout.splitlines()[-1])["sha256"]
        self.assertNotEqual(sha, other)
        self.route_for(other, "--agents-lines", "93", "--result", "Promptfoo=passed",
                       "--result", "GEPA=passed")
        self.assert_route_denied(sha, "another candidate")
        self.route_for(sha, "--result", "Promptfoo=passed")
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "winner\n")

    def test_unbound_route_denied(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        self.route("--result", "Promptfoo=passed")
        self.assert_route_denied(sha, "not bound")

    def test_unrelated_route_does_not_clear_gate(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha)
        target = self.home / "AGENTS.md"
        for unrelated in (False, True):
            if unrelated:
                subprocess.check_output([str(ENTRY), "route", "--event", "pre_edit",
                                         "--query", ""], env=self.env)
            denied = self.approve(sha)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("Promptfoo selected", denied.stderr)
            self.assertEqual(target.read_text(), "baseline\n")
        subprocess.check_output([str(ENTRY), "result", row["route_id"], "Promptfoo", "passed"],
                                env=self.env)
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual(Path(json.loads(approved.stdout)["backup"]).read_text(), "baseline\n")
        self.assertEqual(target.read_text(), "winner\n")

    def test_long_candidate_requires_gepa(self):
        sha = json.loads(self.run_mode("long93").stdout.splitlines()[-1])["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        denied = self.approve(sha)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("GEPA required for 93-line candidate", denied.stderr)
        target = self.home / "AGENTS.md"
        self.assertEqual(target.read_text(), "baseline\n")
        self.route_for(sha, "--agents-lines", "93", "--result", "Promptfoo=passed", "--result", "GEPA=passed")
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual(target.read_text(), "winner\n" * 93)

    def test_negative_last_count(self):
        for command in ([str(ENTRY)], [sys.executable, str(ENTRY.with_name("blackbox.py"))]):
            result = subprocess.run(command + ["last", "--n", "-1"], env=self.env, capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)

    def test_required_skip_then_pass(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha)
        self.assertEqual(row["results"]["GEPA"]["state"], "skipped")
        command = [str(ENTRY), "result", row["route_id"], "Promptfoo"]
        rejected = subprocess.run(command + ["skipped"], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("Promptfoo is required and cannot be skipped", rejected.stderr)
        path = Path(self.env["LOOP_ROUTE_DIR"]) / (row["route_id"] + ".json")
        self.assertEqual(json.loads(path.read_text())["tools"]["Promptfoo"]["state"], "selected")
        self.assertNotEqual(self.approve(sha).returncode, 0)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")
        subprocess.check_output(command + ["passed"], env=self.env)
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual(Path(json.loads(approved.stdout)["backup"]).read_text(), "baseline\n")
        self.assertEqual((self.home / "AGENTS.md").read_text(), "winner\n")

    def test_inline_required_skip(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        rejected = subprocess.run([str(ENTRY), "route", "--event", "prompt_edit",
                                   "--candidate", sha,
                                   "--result", "Promptfoo=skipped"],
                                  env=self.env, capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("Promptfoo is required and cannot be skipped", rejected.stderr)

    def test_required_skip_in_ledger(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha)
        path = Path(self.env["LOOP_ROUTE_DIR"]) / (row["route_id"] + ".json")
        entry = json.loads(path.read_text())
        self.assertIn("Promptfoo", entry["required"])
        entry["tools"]["Promptfoo"]["state"] = "skipped"
        path.write_text(json.dumps(entry))
        denied = self.approve(sha)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("Promptfoo", denied.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")

    def assert_route_denied(self, sha, message):
        denied = self.approve(sha)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn(message, denied.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")
        self.assertFalse(list((self.home / "backups").rglob("AGENTS.md.*")))

    def test_ledger_removed_promptfoo_denied(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha, "--agents-lines", "90", "--result", "GEPA=passed")
        path = Path(self.env["LOOP_ROUTE_DIR"]) / (row["route_id"] + ".json")
        entry = json.loads(path.read_text())
        entry["required"].remove("Promptfoo")
        del entry["tools"]["Promptfoo"]
        path.write_text(json.dumps(entry))
        self.assert_route_denied(sha, "Promptfoo")

    def test_repeat_two_requires_gepa(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha, "--repeat", "2", "--result", "Promptfoo=passed")
        self.assertEqual(row["results"]["GEPA"]["state"], "selected")
        self.assert_route_denied(sha, "GEPA")
        subprocess.check_output([str(ENTRY), "result", row["route_id"], "GEPA", "passed"],
                                env=self.env)
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "winner\n")

    def test_missing_required_outcome_denied(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha)
        path = Path(self.env["LOOP_ROUTE_DIR"]) / (row["route_id"] + ".json")
        entry = json.loads(path.read_text())
        del entry["tools"]["Promptfoo"]
        path.write_text(json.dumps(entry))
        self.assert_route_denied(sha, "Promptfoo missing")

    def test_empty_required_record_denied(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        folder = Path(self.env["LOOP_ROUTE_DIR"])
        folder.mkdir(exist_ok=True)
        entry = {"event": "prompt_edit", "at": datetime.now(timezone.utc).isoformat(),
                 "candidate_sha256": sha, "required": [], "tools": {}}
        (folder / "empty.json").write_text(json.dumps(entry))
        self.assert_route_denied(sha, "no required checks")

    def test_record_without_tools_dict_denied(self):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        row = self.route_for(sha)
        path = Path(self.env["LOOP_ROUTE_DIR"]) / (row["route_id"] + ".json")
        row["tools"] = []
        path.write_text(json.dumps(row))
        self.assert_route_denied(sha, "invalid tools")

    def test_missing_route(self):
        self.check_gate(False)

    def test_pending_route(self):
        self.check_gate(True)

    def check_gate(self, pending):
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        if pending:
            self.route_for(sha, "--result", "Promptfoo=passed")
            row = self.route_for(sha)
        denied = self.approve(sha)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("Promptfoo selected" if pending else "no route record", denied.stderr)
        self.assertEqual((self.home / "AGENTS.md").read_text(), "baseline\n")
        self.assertFalse(list(self.home.rglob("AGENTS.md.*")))
        if pending:
            subprocess.check_call([str(ENTRY), "result", row["route_id"], "Promptfoo", "passed"],
                                  env=self.env, stdout=subprocess.DEVNULL)
            self.assertEqual(self.approve(sha).returncode, 0)
            self.assertEqual((self.home / "AGENTS.md").read_text(), "winner\n")

    def test_route_before_candidate_denied(self):
        self.route("--result", "Promptfoo=passed")
        sha = json.loads(self.run_mode("pass").stdout.splitlines()[-1])["sha256"]
        self.assert_route_denied(sha, "predates")
        self.route_for(sha, "--result", "Promptfoo=passed")
        approved = self.approve(sha)
        self.assertEqual(approved.returncode, 0, approved.stderr)

    def test_old_route_does_not_approve_new_candidate(self):
        first = json.loads(self.run_mode("pass").stdout.splitlines()[-1])
        self.route_for(first["sha256"], "--result", "Promptfoo=passed")
        second = json.loads(self.run_mode("pass").stdout.splitlines()[-1])
        self.assertEqual(first["sha256"], second["sha256"])
        self.assert_route_denied(second["sha256"], "predates")
        self.route_for(second["sha256"], "--result", "Promptfoo=passed")
        approved = self.approve(second["sha256"])
        self.assertEqual(approved.returncode, 0, approved.stderr)

    def test_backup_equal_before_apply(self):
        target = self.home / "AGENTS.md"
        before = target.stat().st_mtime_ns
        result=self.run_mode("pass")
        self.assertEqual(result.returncode,0,result.stderr)
        receipt=json.loads(result.stdout.splitlines()[-1])
        self.route_for(receipt["sha256"], "--result", "Promptfoo=passed")
        self.assertFalse(receipt["applied"])
        self.assertEqual(target.stat().st_mtime_ns, before)
        self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), hashlib.sha256(b"baseline\n").digest())
        candidate = Path(receipt["candidate"])
        self.assertEqual(candidate.read_bytes(), b"winner\n")
        approved = self.approve(receipt["sha256"])
        self.assertEqual(approved.returncode, 0, approved.stderr)
        receipt = json.loads(approved.stdout)
        self.assertEqual(Path(receipt["backup"]).read_text(),"baseline\n")
        self.assertEqual((self.home/"AGENTS.md").read_text(),"winner\n")
        self.assertEqual((self.harness/"AGENTS.md").read_text(),"project-specific\n")

    def test_reject_drift_and_tampering(self):
        result = self.run_mode("pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout.splitlines()[-1])
        sha = receipt["sha256"]
        self.route_for(sha, "--result", "Promptfoo=passed")
        path = Path(receipt["candidate"])
        metadata = path.with_name("candidate.json")
        for wrong in (sha[:12], sha.upper(), "0" * 64):
            self.assertNotEqual(self.approve(wrong, "--candidate", str(path.parent)).returncode, 0)
        for item in (self.checker, self.suite, self.harness / "fixture", self.home / "config.toml", path):
            original = item.read_bytes()
            item.write_bytes(original + b" ")
            self.assertNotEqual(self.approve(sha).returncode, 0, item)
            item.write_bytes(original)
        meta = json.loads(metadata.read_text())
        meta["checks"]["gate"]["pass"] = False
        metadata.write_text(json.dumps(meta))
        self.assertNotEqual(self.approve(sha).returncode, 0)
        self.assertEqual((self.home / "AGENTS.md").read_bytes(), b"baseline\n")
        self.assertFalse(list((self.home / "backups").rglob("AGENTS.md.*")))
