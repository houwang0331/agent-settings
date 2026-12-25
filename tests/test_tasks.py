import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SID = "11111111-2222-3333-4444-555555555555"
SID2 = "66666666-2222-3333-4444-555555555555"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        (self.home / "projects").mkdir()
        (self.home / "repos").mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("AGENTIC_", "SESSION_HISTORY", "CLAUDE_PROJECT", "GIT_"))}
        self.env.update(HOME=str(self.home), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@t")
        self.task = self.home / "projects" / "demo" / "tasks" / "one"

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, script, *args, stdin="", cwd=None, ok=True):
        r = subprocess.run([sys.executable, str(REPO / script), *args], input=stdin, capture_output=True, text=True,
                           cwd=cwd or self.home, env=self.env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        else:
            self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stdout + ("" if ok else r.stderr)

    def make_task(self, *extra):
        self.run_script("bin/p", "project", "demo")
        return self.run_script("bin/p", "task", "demo", "one", "--goal", "Fix it", "--no-open", *extra)

    def cli(self, *args, **k):
        return self.run_script("bin/task.py", *args, cwd=self.task, **k)

    def session(self, sid, lines, cwd=None):
        """lines: (second, role, text). Written as a native Claude Code log."""
        d = self.home / ".claude" / "projects" / "x"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{sid}.jsonl", "a") as f:
            for sec, role, text in lines:
                f.write(json.dumps({"type": role, "uuid": f"{sid}{sec}{text[:20]}", "cwd": str(cwd or self.task),
                                    "timestamp": f"2026-12-01T10:{sec // 60:02d}:{sec % 60:02d}Z",
                                    "message": {"id": f"m{sec}", "content": text if role == "user"
                                                else [{"type": "text", "text": text}]}}) + "\n")

    def hook(self, *args, cwd=None, sid=SID):
        out = self.run_script("hooks/task_hook.py", *args, "--tool", "claude",
                              stdin=json.dumps({"session_id": sid, "cwd": str(cwd or self.task)}))
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def log(self):
        return subprocess.run(["git", "-C", str(self.home / "projects/demo"), "log", "--format=%s"],
                              capture_output=True, text=True).stdout


class TestP(Base):
    def test_local_config(self):
        local = self.home / "local.toml"
        self.env["AGENTIC_CONFIG"] = str(local)
        local.write_text('[claude]\ncommand = "wrap --x claude"\neffort = "low"\n[pi]\ncommand = "pi --y"\n')
        self.assertRegex(self.make_task(), r"&& wrap --x claude --model claude-\S+ --effort low --add-dir")
        self.assertRegex(self.make_task("--agent", "pi"), r"&& pi --y$")
        self.run_script("bin/p", "task", "demo", "one", "--agent", "none", "--no-open", ok=False)
        local.write_text("default_agent = 'none'")
        self.run_script("bin/p", "task", "demo", "one", "--no-open", ok=False)

    def test_create_and_open(self):
        out = self.make_task()
        self.assertIn("--model claude-opus-5-6 --effort high", out)
        self.assertIn("Create task one", self.log())
        self.assertEqual((self.home / "projects/demo/CLAUDE.md").read_text()[:6], "# demo")
        (self.task / "worktrees.txt").write_text(f"{self.home}/repos\n/gone\n")
        out = self.run_script("bin/p", "task", "demo", "one", "--codex", "--no-open")
        self.assertIn("codex --model gpt-6.1-sol -c", out)
        self.assertIn(f"--add-dir {self.home}/repos", out)
        self.assertNotIn("/gone", out)

    def test_current_project(self):
        self.make_task()
        for cwd, name in ((self.home / "projects/demo", "two"), (self.task, "three")):
            out = self.run_script("bin/p", "task", name, "--goal", "Go", "--no-open", cwd=cwd)
            self.assertIn(f"cd {self.home}/projects/demo/tasks/{name} &&", out)
            self.assertIn(f"Create task {name}", self.log())
        self.run_script("bin/p", "project", "other")
        self.run_script("bin/p", "task", "other", "four", "--no-open", cwd=self.task)
        self.assertTrue((self.home / "projects/other/tasks/four/TASK.md").is_file())
        plain = self.home / "projects" / "plain"
        plain.mkdir()
        for cwd in (self.home, plain):
            self.assertIn("is not in a project", self.run_script("bin/p", "task", "five", cwd=cwd, ok=False))

    def test_refuses(self):
        self.run_script("bin/p", "project", "Bad Name", ok=False)
        self.run_script("bin/p", "task", "nope", "x", ok=False)
        code = self.home / "projects" / "code"
        code.mkdir()
        subprocess.run(["git", "init", "-q", str(code)], check=True)
        self.assertIn("already a code repository", self.run_script("bin/p", "project", "code", ok=False))

    def test_existing_folder_is_kept(self):
        d = self.home / "projects" / "demo"
        d.mkdir()
        (d / "note.md").write_text("keep")
        self.run_script("bin/p", "project", "demo")
        self.assertEqual((d / "note.md").read_text(), "keep")
        r = subprocess.run(["git", "-C", str(d), "status", "--porcelain"], capture_output=True, text=True).stdout
        self.assertEqual(r.strip(), "?? note.md")


class TestUpdate(Base):
    def apply(self, *entries, **k):
        return self.cli("apply", stdin=json.dumps({"entries": list(entries)}), **k)

    def test_reads_each_event_once(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "done zip")])
        self.session(SID2, [(1, "user", "elsewhere")], cwd=self.home)
        out = self.cli("pending")
        self.assertIn("use zip", out)
        self.assertNotIn("elsewhere", out)
        self.assertIn("use zip", self.cli("pending"), "a batch that was not applied is printed again")
        self.apply({"type": "D", "text": "Use\nzip.", "session": SID[:8], "ts": "2026-12-01T10:00:01Z"},
                   {"type": "K", "text": "Zip is fast."})
        self.assertRegex((self.task / "TASK.md").read_text(), r"- D1 \| 2026-1\d-\d\d \d\d:\d\d \| 11111111 \| Use zip\.")
        self.assertIn("Update task one", self.log())
        self.assertIn("NOTHING NEW", self.cli("pending"))
        self.session(SID, [(3, "user", "no, use tar")])
        out = self.cli("pending")
        self.assertIn("use tar", out)
        self.assertNotIn("use zip", out)
        self.apply({"type": "D", "text": "Use tar.", "replaces": "D1"})
        self.assertIn("| Replaces D1. Use tar.", (self.task / "TASK.md").read_text())

    def test_bad_entry_changes_nothing(self):
        self.make_task()
        self.session(SID, [(1, "user", "hello")])
        self.cli("pending")
        before = (self.task / "TASK.md").read_text()
        for bad in ({"type": "X", "text": "a"}, {"type": "D", "text": ""}, {"type": "D", "text": "a", "replaces": "D9"},
                    {"type": "D", "text": "a", "session": "zzz"}):
            self.apply({"type": "S", "text": "good"}, bad, ok=False)
        self.assertEqual((self.task / "TASK.md").read_text(), before)
        self.assertIn("hello", self.cli("pending"))

    def test_batches_cover_everything_once(self):
        self.make_task()
        for sid in (SID, SID2):
            # pairs of events share one time, to check that a batch never splits them
            self.session(sid, [(i // 2, "user" if i % 2 else "assistant", f"<{sid[:4]}-{i}> " + "x" * 3000)
                               for i in range(20)])
        seen, rounds = "", 0
        while "NOTHING NEW" not in (out := self.cli("pending")):
            seen, rounds = seen + out, rounds + 1
            self.apply()
            self.assertLess(rounds, 20)
        self.assertGreater(rounds, 2)
        for sid in (SID, SID2):
            for i in range(20):
                self.assertEqual(seen.count(f"<{sid[:4]}-{i}>"), 1)

    def test_adds_earlier_session(self):
        self.session(SID, [(1, "user", "started elsewhere")], cwd=self.home)
        subprocess.run([sys.executable, str(REPO / "session-history/save_sessions.py"), "all"], env=self.env,
                       check=True, capture_output=True)
        self.make_task("--session", SID[:8])
        self.assertIn("started elsewhere", self.cli("pending"))

    def test_rules_candidates_knowledge(self):
        self.make_task()
        self.cli("rule", "task", "Never delete decks")
        self.cli("rule", "task", "Never delete any file", "--replaces", "R1")
        self.assertEqual((self.task / "RULES.md").read_text().count("\n- R"), 2)
        self.cli("rule", "project", "Use metric units")
        self.assertIn("| Use metric units", (self.home / "projects/demo/AGENTS.md").read_text())
        self.session(SID, [(1, "user", "x")])
        self.cli("pending")
        self.apply({"type": "K", "text": "fact"}, {"type": "P", "text": "steps"})
        self.cli("knowledge", "shared", "Zip is fast", stdin="Because.")
        self.assertIn("(zip-is-fast.md)", (self.home / "data/agentic-code/knowledge/index.md").read_text())
        self.cli("mark", "K1", "saved: x")
        out = self.cli("candidates")
        self.assertIn("P1", out)
        self.assertNotIn("K1", out)
        self.cli("mark", "K1", "again", ok=False)


class TestHooks(Base):
    def test_start(self):
        self.make_task()
        self.cli("rule", "task", "Never delete decks")
        self.assertIn("Never delete decks", self.hook("start", "rules"))
        self.assertIn("Fix it", self.hook("start", "task"))
        self.assertIn(SID, json.loads((self.task / "sessions.json").read_text()))
        self.assertIn("Tasks: one", self.hook("start", "task", cwd=self.home / "projects/demo"))
        self.assertEqual(self.hook("start", "task", cwd=self.home), "")

    def test_reports_missed_session(self):
        self.make_task()
        self.hook("record")
        self.session(SID, [(1, "user", "please fix"), (2, "assistant", "ok")])
        self.cli("pending")
        self.assertIn("may be out of date", self.hook("start", "task", sid=SID2))
        self.assertNotIn("may be out of date", self.hook("start", "task", sid=SID))
        self.cli("apply", stdin='{"entries": []}')
        self.session(SID, [(5, "user", "<command-message>task-update</command-message>"), (6, "assistant", "Finished.")])
        self.cli("pending")
        self.assertNotIn("may be out of date", self.hook("start", "task", sid=SID2))

    def test_long_task_fits(self):
        self.make_task()
        with open(self.task / "TASK.md", "a") as f:
            for i in range(1, 200):
                r = "Replaces D1. " if i == 199 else ""
                f.write(f"- D{i} | 2026-12-01 10:00 | {r}decision {i} {'y' * 60}\n- S{i} | 2026-12-01 10:00 | state {i}\n")
        t = self.hook("start", "task")
        self.assertLessEqual(len(t), 9500)
        for want in ("Fix it", "decision 199", "state 199", "older valid decisions did not fit"):
            self.assertIn(want, t)
        self.assertNotIn("decision 1 ", t)

    def test_error_is_reported(self):
        self.make_task()
        (self.task / "sessions.json").write_text("{broken")
        self.assertIn("start hook failed", self.hook("start", "task"))

    def guard(self, tool, cwd=None, **inp):
        out = self.run_script("hooks/guard_hook.py", stdin=json.dumps(
            {"tool_name": tool, "tool_input": inp, "cwd": str(cwd or self.home)}))
        return bool(out)

    def test_guard(self):
        repo = self.home / "repos" / "app"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (self.home / "link").symlink_to(repo / "a.txt")
        blocked = [("Edit", {"file_path": str(repo / "a.txt")}), ("Write", {"file_path": str(self.home / "link")}),
                   ("apply_patch", {"command": f"*** Begin Patch\n*** Update File: {repo}/a.txt\n"}),
                   ("Bash", {"command": "echo x > ~/repos/app/a.txt".replace("~", str(self.home))}),
                   ("Bash", {"command": f"cat b | tee -a {repo}/a.txt"}),
                   ("Bash", {"command": f"cd /tmp && sed -i '' s/a/b/ {repo}/a.txt"})]
        for tool, inp in blocked:
            self.assertTrue(self.guard(tool, **inp), inp)
        self.assertTrue(self.guard("Bash", cwd=repo, command="echo x >> a.txt"))
        for tool, inp in [("Edit", {"file_path": str(self.home / "x")}),
                          ("Bash", {"command": f"cat {repo}/a.txt 2>&1 | grep x > /dev/null"}),
                          ("Bash", {"command": f"git -C {repo} status 2>/dev/null"}),
                          ("Bash", {"command": "echo 'unclosed"})]:
            self.assertFalse(self.guard(tool, **inp), inp)

    def test_worktree(self):
        self.make_task()
        repo = self.home / "repos" / "app"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        self.assertIn("no commit", self.run_script("bin/worktree.py", "app", cwd=self.task, ok=False))
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=self.env)
        self.assertIn("started from main", self.run_script("bin/worktree.py", "app", cwd=self.task))
        self.assertIn("already exists", self.run_script("bin/worktree.py", "app", cwd=self.task))
        wt = self.home / "wt/app/demo-one"
        self.assertEqual((self.task / "worktrees.txt").read_text(), f"{wt}\n")
        self.assertFalse(self.guard("Edit", file_path=str(wt / "a.txt")))
        self.assertIn(f"--add-dir {wt}", self.run_script("bin/p", "task", "demo", "one", "--no-open"))


if __name__ == "__main__":
    unittest.main()
