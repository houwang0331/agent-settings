import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))
import tasklib  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
SID2 = "66666666-2222-3333-4444-555555555555"
HALF = f"{datetime.now().year}H{1 if datetime.now().month < 7 else 2}"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # a background save can still write there
        self.home = Path(self.tmp.name).resolve()
        (self.home / "projects").mkdir()
        (self.home / "repos").mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("AGENTIC_", "SESSION_HISTORY", "CLAUDE_PROJECT", "GIT_"))}
        self.env.update(HOME=str(self.home), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@t")
        self.task = self.home / "projects" / "demo" / "tasks" / "one"
        # No test may start a real agent. The fake ones answer with the text in the file "answer-<name>", and fail without it.
        (self.home / "fake").mkdir()
        for name in ("claude", "codex"):
            f = self.home / "fake" / name
            f.write_text(f"#!/bin/sh\ncat > '{self.home}/prompt-{name}'\nenv > '{self.home}/env-{name}'\ncat '{self.home}/answer-{name}'\n")
            f.chmod(0o755)
        self.env["PATH"] = f"{self.home / 'fake'}:{self.env['PATH']}"
        for k in [k for k in self.env if k.startswith(("CLAUDE", "CODEX", "HERDR"))]:
            del self.env[k]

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
        (self.home / "projects/demo").mkdir(exist_ok=True)  # an existing folder stays where it is
        self.run_script("bin/p", "project", "demo")
        return self.run_script("bin/p", "task", "demo", "one", "--goal", "Fix it", "--no-open", *extra)

    def cli(self, *args, **k):
        return self.run_script("bin/task.py", *args, cwd=self.task, **k)

    def session(self, sid, lines, cwd=None):
        """lines: (second, role, text). Written as a native Claude Code log. The role "summary" is the summary after a compact."""
        d = self.home / ".claude" / "projects" / "x"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{sid}.jsonl", "a") as f:
            for sec, role, text in lines:
                compact, role = role == "summary", "user" if role == "summary" else role
                f.write(json.dumps({"type": role, "uuid": f"{sid}{sec}{text[:20]}", "cwd": str(cwd or self.task),
                                    **({"isCompactSummary": True} if compact else {}),
                                    "timestamp": f"2026-12-01T10:{sec // 60:02d}:{sec % 60:02d}Z",
                                    "message": {"id": f"m{sec}", "content": text if role == "user"
                                                else [{"type": "text", "text": text}]}}) + "\n")

    def hook(self, *args, cwd=None, sid=SID):
        out = self.run_script("hooks/task_hook.py", *args, "--tool", "claude",
                              stdin=json.dumps({"session_id": sid, "cwd": str(cwd or self.task)}))
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def guard(self, tool, cwd=None, **inp):
        out = self.run_script("hooks/guard_hook.py", stdin=json.dumps(
            {"tool_name": tool, "tool_input": inp, "cwd": str(cwd or self.home)}))
        return out

    def folders(self, out):
        """The folders that `p task` gives Claude Code for this session"""
        self.assertNotIn("--add-dir", out)
        words = shlex.split(out.strip().splitlines()[-1])
        return json.loads(words[words.index("--settings") + 1])["permissions"]["additionalDirectories"] if "--settings" in words else []

    def log(self):
        return subprocess.run(["git", "-C", str(self.home / "projects/demo"), "log", "--format=%s"],
                              capture_output=True, text=True).stdout


class TestSender(Base):
    def test_sender(self):
        block = '\n\n<pasted_content id="3ba0">\n[from {}] use tar\n\nand more\n</pasted_content id="3ba0">\n'
        cos = block.format("CoS")
        for text, by in (("[from CoS] use tar", "COS"), (cos, "COS"), (block.format("script"), "SCRIPT"),
                         (cos + "<system-reminder>x</system-reminder>", "COS"), ("use tar", "USER"),
                         (cos + "\nIs this right?", "USER"), ("Is this right?" + cos, "USER"), ("Is this right? [from CoS] use tar", "USER"),
                         ("This" + cos + "or this?" + cos, "USER"), (cos + cos.replace("3ba0", "4ba0"), "USER"),
                         ('<pasted_content id="1">\nmy text [from CoS]\n</pasted_content id="1">', "USER")):
            with self.subTest(text):
                self.assertEqual(tasklib.sender(text), by)

    def test_a_wrapped_message_in_task_md(self):
        self.make_task()
        long = "[from CoS] use tar " + "x" * 13000  # `pending` leaves out the middle of a long message
        self.session(SID, [(5, "user", f'<pasted_content id="a1">\n{long}\n</pasted_content id="a1">'), (6, "assistant", "ok")])
        self.assertIn("] COS: <pasted_content", self.cli("pending"))
        self.cli("apply", stdin=json.dumps({"entries": [{"type": "D", "text": "Use tar."}]}))
        self.assertIn("By CoS. Use tar.", (self.task / "TASK.md").read_text())
        self.session(SID, [(8, "user", 'Yes, do this:\n<pasted_content id="a2">\n[from CoS] use zip\n</pasted_content id="a2">\n'), (9, "assistant", "ok")])
        self.assertIn("] USER: Yes, do this", self.cli("pending"))
        self.cli("apply", stdin=json.dumps({"entries": [{"type": "D", "text": "Use zip.", "replaces": "D1"}]}))
        self.assertRegex((self.task / "TASK.md").read_text(), r"\| Replaces D1\. Use zip\.")


class TestP(Base):
    def test_local_config(self):
        local = self.home / "local.toml"
        self.env["AGENTIC_CONFIG"] = str(local)
        local.write_text('[claude]\ncommand = "wrap --x claude"\neffort = "low"\n[pi]\ncommand = "pi --y"\n')
        self.assertRegex(self.make_task(), r"&& wrap --x claude --model claude-\S+ --effort low --settings '\{")
        self.assertRegex(self.make_task("--agent", "pi"), r"&& pi --y$")
        self.run_script("bin/p", "task", "demo", "one", "--agent", "none", "--no-open", ok=False)
        local.write_text("default_agent = 'none'")
        self.run_script("bin/p", "task", "demo", "one", "--no-open", ok=False)

    def test_folders_in_the_user_settings(self):
        self.make_task()
        project, data = f"{self.home}/projects/demo", f"{self.home}/data/agentic-code"
        f = self.home / ".claude/settings.json"
        f.parent.mkdir(exist_ok=True)
        for text, want in (((REPO / "claude/settings.json").read_text(), [project]), ("{broken", [project, data]), ("[]", [project, data]),
                           ('{"permissions": null}', [project, data]), ('{"permissions": {"additionalDirectories": ["docs", "~"]}}', [project, data]),
                           (json.dumps({"permissions": {"additionalDirectories": [project, data + "/"]}}), [])):
            with self.subTest(text[:60]):
                f.write_text(text)
                self.assertEqual(self.folders(self.run_script("bin/p", "task", "demo", "one", "--no-open")), want)
        f.write_text((REPO / "claude/settings.json").read_text())
        out = self.run_script("bin/p", "task", "demo", "one", "--codex", "--no-open")
        self.assertIn(f"--add-dir {project} --add-dir {data}", out)
        self.assertNotIn("--settings", out)
        self.env["CLAUDE_CONFIG_DIR"] = str(self.home / "other")
        self.assertEqual(self.folders(self.run_script("bin/p", "task", "demo", "one", "--no-open")), [project, data])
        del self.env["CLAUDE_CONFIG_DIR"]
        self.assertNotIn("data/agentic-code", self.run_script("bin/p", "cos", "--no-open"))
        local = self.home / "local.toml"
        self.env["AGENTIC_CONFIG"] = str(local)
        for own in ("--settings mine.json", "--settings=mine.json"):
            local.write_text(f'[claude]\ncommand = "claude {own}"\n')
            out = self.run_script("bin/p", "task", "demo", "one", "--no-open")
            self.assertEqual(out.count("--settings"), 1)
            self.assertIn(f"{own} --model", out)
            self.assertTrue(out.strip().endswith(f"--add-dir {project}"), out)

    def test_a_folder_with_skills(self):
        self.make_task()
        for name in ("plain", "skills"):
            (self.home / "wt" / name / ".claude").mkdir(parents=True)
        (self.home / "wt/skills/.claude/skills").mkdir()
        (self.task / "worktrees.txt").write_text(f"{self.home}/wt/skills\n{self.home}/wt/plain\n")
        out = self.run_script("bin/p", "task", "demo", "one", "--no-open").strip()
        self.assertTrue(out.endswith(f"' --add-dir {self.home}/wt/skills"), out)
        words = shlex.split(out)
        self.assertEqual(json.loads(words[words.index("--settings") + 1])["permissions"]["additionalDirectories"][2:], [f"{self.home}/wt/plain"])

    def test_create_and_open(self):
        out = self.make_task()
        self.assertIn("--model claude-opus-5-6 --effort high", out)
        self.assertIn("Create task one", self.log())
        self.assertEqual((self.home / "projects/demo/CLAUDE.md").read_text()[:6], "# demo")
        (self.task / "worktrees.txt").write_text(f"{self.home}/repos\n/gone\n")
        self.assertEqual(self.folders(self.run_script("bin/p", "task", "demo", "one", "--no-open")),
                         [f"{self.home}/projects/demo", f"{self.home}/data/agentic-code", f"{self.home}/repos"])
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
        self.assertTrue((self.home / "projects" / HALF / "other/tasks/four/TASK.md").is_file())
        plain = self.home / "projects" / "plain"
        plain.mkdir()
        for cwd in (self.home, plain):
            self.assertIn("is not in a project", self.run_script("bin/p", "task", "five", cwd=cwd, ok=False))

    def test_half_year_folders(self):
        old = self.home / "projects/2020H1/first"
        (old / "tasks").mkdir(parents=True)
        self.run_script("bin/p", "project", "first")
        self.assertTrue((old / "AGENTS.md").is_file(), "a project never moves")
        self.assertFalse((self.home / "projects" / HALF).exists())
        self.assertIn(f"cd {old}/tasks/a &&", self.run_script("bin/p", "task", "first", "a", "--goal", "G", "--no-open"))
        self.assertIn("first/a", self.hook("start", "task", cwd=old / "tasks/a"))
        self.assertIn("Tasks: a.", self.hook("start", "task", cwd=old))
        self.assertEqual(self.hook("start", "task", cwd=old.parent), "")
        self.assertIn("belongs to the agent", self.run_script("bin/p", "project", "cos", ok=False))
        repo = self.home / "repos/2020H1/app"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=self.env)
        self.assertIn(f"main clone {repo}", self.guard("Edit", file_path=str(repo / "a.txt")))
        self.assertFalse(self.guard("Edit", file_path=str(repo.parent / "a.txt")))
        self.run_script("bin/worktree.py", "app", cwd=old / "tasks/a")
        self.assertTrue((self.home / "wt/app/first-a").is_dir())

    def test_old_tasks_are_hidden(self):
        self.make_task()
        self.run_script("bin/p", "project", "other")
        self.run_script("bin/p", "task", "other", "two", "--goal", "Go", "--no-open")
        for days, shown, project in ((29, True, True), (31, False, True), (101, False, False)):
            when = time.time() - days * 86400
            os.utime(self.task / "TASK.md", (when, when))
            out = self.run_script("bin/p", "status")
            self.assertEqual(("  one:" in out, "demo:" in out, "older task" in out), (shown, project, not shown), days)
        self.assertIn("  one:", self.run_script("bin/p", "status", "--all"))
        self.session(SID, [(1, "user", "hello")])
        self.hook("record")  # a new session makes the task recent
        self.assertIn("  one:", self.run_script("bin/p", "status"))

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

    def test_compact_summary_is_not_from_the_user(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "half"), (3, "summary", "The user wants tar"), (4, "assistant", "rest")])
        out = self.cli("pending")
        self.assertIn("USER: use zip", out)
        self.assertIn("AGENT: rest", out)
        self.assertNotIn("wants tar", out)
        self.apply({"type": "D", "text": "Use zip.", "session": SID[:8], "ts": "2026-12-01T10:00:01Z"})
        self.session(SID, [(5, "summary", "The user wants tar")])
        self.assertIn("NOTHING NEW", self.cli("pending"))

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


class TestSave(Base):
    """Saving per session, by a background agent, and who decided"""

    def answer(self, name, *entries):
        (self.home / f"answer-{name}").write_text("Here it is:\n" + json.dumps({"entries": list(entries)}))

    def text(self):
        return (self.task / "TASK.md").read_text()

    def test_a_session_saves_only_its_own_messages(self):
        self.make_task()
        self.session(SID, [(1, "user", "mine")])
        self.session(SID2, [(1, "user", "other")])
        self.env["CLAUDE_CODE_SESSION_ID"] = SID
        out = self.cli("pending")
        self.assertIn("mine", out)
        self.assertNotIn("other", out)
        self.env["CLAUDE_CODE_SESSION_ID"] = SID2
        self.assertIn("other", self.cli("pending"))
        self.cli("apply", stdin='{"entries": [{"type": "S", "text": "from two"}]}')
        self.env["CLAUDE_CODE_SESSION_ID"] = SID
        self.cli("apply", stdin='{"entries": [{"type": "S", "text": "from one"}]}')
        self.assertRegex(self.text(), r"S1 .*66666666 \| from two\n- S2 .*11111111 \| from one")
        self.assertIn("NOTHING NEW", self.cli("pending", "--all"))

    def test_background_save(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "ok")])
        self.env["HERDR_PANE_ID"] = "w1:p1"
        self.assertIn("NOT SAVED", self.cli("save", ok=False))
        self.assertEqual(self.text().count("- D"), 0)
        self.answer("codex", {"type": "D", "text": "Use zip.", "ts": "2026-12-01 03:00", "session": SID[:8]})
        out = self.cli("save", SID[:8])
        self.assertIn("1 new entries", out)
        self.assertIn("| Use zip.", out)
        self.assertRegex(self.text(), r"- D1 \| 2026-1\d-\d\d \d\d:00 \| 11111111 \| Use zip\.", "a wrong time is replaced")
        self.assertIn("USER: use zip", (self.home / "prompt-codex").read_text())
        self.assertNotIn("HERDR_PANE_ID", (self.home / "env-codex").read_text())
        self.assertEqual(self.cli("save").strip(), "DONE")

    def test_background_save_refuses_bad_answers(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        (self.home / "answer-claude").write_text("I cannot do that")
        self.answer("codex", {"type": "D", "text": "x", "replaces": "D7"})
        self.assertIn("Cannot replace D7", self.cli("save", ok=False))
        self.assertIn("use zip", self.cli("pending"))

    def test_older_session_is_saved_first(self):
        self.make_task()
        self.session(SID, [(30, "user", "newer")])
        self.session(SID2, [(1, "user", "older")])
        self.answer("claude", {"type": "S", "text": "state"})
        self.cli("save")
        self.assertRegex(self.text(), r"S1 .*66666666.*\n- S2 .*11111111")

    def test_only_one_save_wins(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        self.cli("pending")
        self.answer("claude", {"type": "D", "text": "Use zip."})
        self.cli("save")
        self.assertIn("in the meantime", self.cli("apply", stdin='{"entries": [{"type": "D", "text": "Again."}]}', ok=False))
        self.assertNotIn("Again", self.text())

    def test_cos_cannot_replace_a_decision_of_the_user(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        self.cli("pending")
        self.cli("apply", stdin='{"entries": [{"type": "D", "text": "Use zip."}]}')
        self.session(SID, [(5, "user", "[from CoS] use tar"), (6, "assistant", "ok")])
        self.assertIn("COS: [from CoS] use tar", self.cli("pending"))
        out = self.cli("apply", stdin='{"entries": [{"type": "D", "text": "Use tar.", "replaces": "D1"}]}', ok=False)
        self.assertIn("only the user can replace it", out)
        self.cli("apply", stdin='{"entries": [{"type": "D", "text": "Name it a.tar."}]}')
        self.assertIn("| By CoS. Name it a.tar.", self.text())
        self.session(SID, [(9, "user", "name it b.zip")])
        self.cli("pending")
        self.cli("apply", stdin='{"entries": [{"type": "D", "text": "Name it b.zip.", "replaces": "D2"}]}')
        self.assertIn("| Replaces D2. Name it b.zip.", self.text())

    def test_end_of_a_session_starts_the_save(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        self.answer("claude", {"type": "D", "text": "Use zip."})
        self.run_script("hooks/task_hook.py", "record", "--tool", "claude",
                        stdin=json.dumps({"session_id": SID, "cwd": str(self.task), "hook_event_name": "SessionEnd"}))
        end = time.time() + 15
        while "Use zip" not in self.text() and time.time() < end:
            time.sleep(0.1)
        self.assertIn("Use zip", self.text())
        self.cli("save")  # wait for the other one to finish, before the folder is removed

    def test_working_session_is_left_alone(self):
        self.make_task()
        self.hook("record")
        d = self.home / ".claude/projects/x"
        d.mkdir(parents=True)
        time.sleep(0.01)
        soon = datetime.now(timezone.utc)
        (d / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "uuid": "u", "cwd": str(self.task), "timestamp": soon.isoformat(),
                                                    "message": {"content": "go"}}) + "\n")
        self.assertIn("its agent works now", self.cli("save"))
        cards = self.home / "data/agentic-code/cards"
        cards.mkdir()
        (cards / "terminals.json").write_text(json.dumps({"w1:p1": {"claude": [SID, ""]}}))
        herdr = self.home / "fake/herdr"
        herdr.write_text("""#!/bin/sh\necho '{"result": {"agents": []}}'\n""")
        herdr.chmod(0o755)
        self.answer("claude", {"type": "S", "text": "It crashed."})
        self.cli("save")
        self.assertIn("It crashed.", self.text(), "its terminal has no agent now")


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
        self.assertIn(f"task.py save {SID[:8]}", self.hook("start", "task", sid=SID2))
        self.assertNotIn("task.py save", self.hook("start", "task", sid=SID))
        self.assertNotIn("may not change code", self.hook("start", "task", sid=SID))
        self.env["AGENTIC_NO_CODE"] = "1"
        self.assertIn("may not change code", self.hook("start", "task", sid=SID))
        del self.env["AGENTIC_NO_CODE"]
        self.cli("apply", stdin='{"entries": []}')
        self.session(SID, [(5, "user", "<command-message>task-update</command-message>"), (6, "assistant", "Finished.")])
        self.cli("pending")
        self.assertNotIn("task.py save", self.hook("start", "task", sid=SID2))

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

    def test_guard(self):
        repo = self.home / "repos" / "app"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (self.home / "link").symlink_to(repo / "a.txt")
        blocked = [("Edit", {"file_path": str(repo / "a.txt")}), ("Write", {"file_path": str(self.home / "link")}),
                   ("apply_patch", {"command": f"*** Begin Patch\n*** Update File: {repo}/a.txt\n"}),
                   ("Bash", {"command": "echo x > ~/repos/app/a.txt".replace("~", str(self.home))}),
                   ("Bash", {"command": f"cat b | tee -a {repo}/a.txt"}),
                   ("Bash", {"command": f"cd {repo} && printf x > a.txt"}),
                   ("Bash", {"command": f'f={repo}/a.txt; cat "$f" || {{ printf x > "$f" && ls; }}'}),
                   ("Bash", {"command": f"R={self.home}/repos; cd $R/app; sed -i '' s/a/b/ a.txt"}),
                   ("Bash", {"command": f"cd /tmp && sed -i '' s/a/b/ {repo}/a.txt"})]
        for tool, inp in blocked:
            self.assertTrue(self.guard(tool, **inp), inp)
        self.assertTrue(self.guard("Bash", cwd=repo, command="echo x >> a.txt"))
        tree = {"file_path": str(self.home / "wt/app/demo-one/a.txt")}
        self.assertFalse(self.guard("Edit", **tree))
        self.env["AGENTIC_NO_CODE"] = "1"
        self.assertTrue(self.guard("Edit", **tree))
        self.assertFalse(self.guard("Write", file_path=str(self.home / "projects/demo/tasks/one/outputs/r.md")))
        del self.env["AGENTIC_NO_CODE"]
        for tool, inp in [("Edit", {"file_path": str(self.home / "x")}),
                          ("Bash", {"command": f"cat {repo}/a.txt 2>&1 | grep x > /dev/null"}),
                          ("Bash", {"command": f"git -C {repo} status 2>/dev/null"}),
                          ("Bash", {"command": f"cd {repo} && cat a.txt > /tmp/x"}),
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
        self.assertIn(str(wt), self.folders(self.run_script("bin/p", "task", "demo", "one", "--no-open")))


class TestOwnProject(Base):
    """Only the project agent-settings may change the repository agent-settings, and the same for tool-settings."""
    place = HALF  # the folder in projects/ that holds the project agent-settings

    def setUp(self):
        super().setUp()
        self.make_task()
        (self.home / "projects" / self.place / "agent-settings").mkdir(parents=True)
        for name in ("agent-settings", "tool-settings"):
            repo = self.home / "repos" / name
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=self.env)
        self.run_script("bin/p", "project", "agent-settings")
        self.run_script("bin/p", "task", "agent-settings", "two", "--goal", "x", "--no-open")
        self.own = self.home / "projects" / self.place / "agent-settings/tasks/two"
        self.assertTrue((self.own / "TASK.md").is_file())

    def test_worktree(self):
        for name in ("agent-settings", "tool-settings"):
            out = self.run_script("bin/worktree.py", name, cwd=self.task, ok=False)
            self.assertIn(f"p task {name} <task>", out)
            self.assertIn("project demo", out)
        self.assertIn("p task agent-settings", self.run_script("bin/worktree.py", "agent-settings", "--slug", "x",
                                                               cwd=self.task.parent.parent, ok=False))
        self.assertFalse((self.home / "wt").exists())
        self.assertFalse((self.task / "worktrees.txt").exists())
        self.assertIn("Created", self.run_script("bin/worktree.py", "agent-settings", cwd=self.own))
        self.assertIn("p task tool-settings", self.run_script("bin/worktree.py", "tool-settings", cwd=self.own, ok=False))
        self.assertIn("Created", self.run_script("bin/worktree.py", "agent-settings", "--slug", "x"), "outside every project")

    def test_guard(self):
        tree = self.home / "wt/agent-settings/agent-settings-two"
        tree.mkdir(parents=True)
        f = str(tree / "a.txt")
        for tool, inp in [("Edit", {"file_path": f}), ("NotebookEdit", {"notebook_path": f}), ("Bash", {"command": f"echo x > {f}"}),
                          ("apply_patch", {"command": f"*** Begin Patch\n*** Update File: {f}\n"}),
                          ("Write", {"file_path": str(self.home / "repos/agent-settings/a.txt")})]:
            self.assertIn("p task agent-settings <task>", self.guard(tool, cwd=self.task, **inp), inp)
        self.assertFalse(self.guard("Bash", cwd=self.task, command=f"cat {f} > /dev/null"))
        self.assertFalse(self.guard("Edit", cwd=self.task, file_path=str(self.home / "wt/app/demo-one/a.txt")), "another repository")
        self.assertFalse(self.guard("Edit", cwd=self.own, file_path=f))
        self.assertIn("p task tool-settings", self.guard("Edit", cwd=self.own, file_path=str(self.home / "wt/tool-settings/x/a.txt")))
        self.assertIn("in the main clone", self.guard("Edit", cwd=self.own, file_path=str(self.home / "repos/agent-settings/a.txt")))
        self.assertFalse(self.guard("Edit", file_path=f), "outside every project")
        self.env["CLAUDE_PROJECT_DIR"] = str(self.task)
        self.assertIn("p task agent-settings", self.guard("Edit", cwd=tree, file_path=f), "the agent changed its folder")

    def test_a_task_with_an_older_worktree_can_finish(self):
        tree = self.home / "wt/agent-settings/demo-one"
        tree.parent.mkdir(parents=True)
        subprocess.run(["git", "-C", str(self.home / "repos/agent-settings"), "worktree", "add", "-q", str(tree)], check=True, env=self.env)
        (self.task / "worktrees.txt").write_text(f"{tree}\n")
        self.assertFalse(self.guard("Edit", cwd=self.task, file_path=str(tree / "a.txt")))
        self.assertIn("already exists", self.run_script("bin/worktree.py", "agent-settings", cwd=self.task))
        self.assertIn("in the main clone", self.guard("Edit", cwd=self.task, file_path=str(self.home / "repos/agent-settings/a.txt")))
        self.assertIn("p task tool-settings", self.guard("Edit", cwd=self.task, file_path=str(self.home / "wt/tool-settings/x/a.txt")))
        subprocess.run(["git", "-C", str(self.home / "repos/agent-settings"), "worktree", "remove", str(tree)], check=True)
        self.assertIn("p task agent-settings", self.guard("Edit", cwd=self.task, file_path=str(tree / "a.txt")))


class TestOwnProjectOutsideAHalfYear(TestOwnProject):
    """The same with the project directly in projects/"""
    place = ""


if __name__ == "__main__":
    unittest.main()
