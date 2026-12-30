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
import taskfile  # noqa: E402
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

    def apply(self, *changes, **k):
        return self.cli("apply", stdin=json.dumps({"changes": list(changes)}), **k)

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
        self.cli("apply", stdin=json.dumps({"changes": [{"add": "D", "text": "Use tar."}]}))
        self.assertIn("By CoS. Use tar.", (self.task / "TASK.md").read_text())
        self.session(SID, [(8, "user", 'Yes, do this:\n<pasted_content id="a2">\n[from CoS] use zip\n</pasted_content id="a2">\n'), (9, "assistant", "ok")])
        self.assertIn("] USER: Yes, do this", self.cli("pending"))
        self.cli("apply", stdin=json.dumps({"changes": [{"add": "D", "text": "Use zip.", "replaces": "D1"}]}))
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
    def test_reads_each_event_once(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "done zip")])
        self.session(SID2, [(1, "user", "elsewhere")], cwd=self.home)
        out = self.cli("pending")
        self.assertIn("use zip", out)
        self.assertNotIn("elsewhere", out)
        self.assertIn("use zip", self.cli("pending"), "a batch that was not applied is printed again")
        self.apply({"add": "D", "text": "Use\nzip.", "session": SID[:8], "ts": "2026-12-01T10:00:01Z"},
                   {"add": "C", "text": "Zip is slow."})
        self.assertRegex((self.task / "TASK.md").read_text(), r"- D1 \| 2026-1\d-\d\d \d\d:\d\d \| 11111111 \| Use zip\.")
        self.assertIn("Update task one", self.log())
        self.assertIn("NOTHING NEW", self.cli("pending"))
        self.session(SID, [(3, "user", "no, use tar")])
        out = self.cli("pending")
        self.assertIn("use tar", out)
        self.assertNotIn("use zip", out)
        self.apply({"add": "D", "text": "Use tar.", "replaces": "D1"})
        self.assertIn("| Replaces D1. Use tar.", (self.task / "TASK.md").read_text())

    def test_compact_summary_is_not_from_the_user(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "half"), (3, "summary", "The user wants tar"), (4, "assistant", "rest")])
        out = self.cli("pending")
        self.assertIn("USER: use zip", out)
        self.assertIn("AGENT: rest", out)
        self.assertNotIn("wants tar", out)
        self.apply({"add": "D", "text": "Use zip.", "session": SID[:8], "ts": "2026-12-01T10:00:01Z"})
        self.session(SID, [(5, "summary", "The user wants tar")])
        self.assertIn("NOTHING NEW", self.cli("pending"))

    def test_bad_entry_changes_nothing(self):
        self.make_task()
        self.session(SID, [(1, "user", "hello")])
        self.cli("pending")
        before = (self.task / "TASK.md").read_text()
        for bad in ({"add": "S", "text": "a"}, {"add": "D", "text": ""}, {"add": "D", "text": "a", "replaces": "D9"}, "x", {"text": "a"},
                    {"add": "D", "text": "a", "session": "zzz"}, {"remove": "O1", "reason": "done"}, {"add": "F", "text": "a", "replaces": "D1"},
                    {"add": "F", "text": "outputs/no.md: a"}, {"add": "O", "text": "a", "before": "O7"}, {"add": "D", "text": "a", "remove": "O1"},
                    {"file": "mem/K_a.md", "text": "# a"}):
            self.apply({"add": "F", "text": "good"}, bad, ok=False)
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

    def test_rules(self):
        self.make_task()
        rules, log = self.task / "RULES.md", self.task / "log.md"
        self.cli("rule", "task", "Never delete decks")
        self.cli("rule", "task", "Never delete any file", "--replaces", "R1")
        self.assertRegex(rules.read_text(), r"^# Rules\n- R2 \| .* \| Replaces R1\. Never delete any file\n$")
        self.assertRegex(log.read_text(), r"- R1 \| .*Never delete decks\n  - .*\| replaced by R2")
        self.cli("rule", "task", "--remove", "R1", ok=False)
        self.cli("rule", "task", "--remove", "R2", "--reason", "too strict")
        self.assertRegex(log.read_text(), r"- R2 .*\n  - .*\| too strict")
        self.cli("rule", "task", "Ask first")
        self.assertIn("- R3 |", rules.read_text(), "an ID is not used again")
        for bad in ((), ("x", "--remove", "R3"), ("--remove", "R3", "--replaces", "R3")):
            self.cli("rule", "task", *bad, ok=False)
        self.assertIn("Remove rule R2", self.log())

    def test_project_rules_and_decisions(self):
        self.make_task()
        project = self.home / "projects/demo"
        self.cli("rule", "project", "Use metric units")
        self.cli("decision", "Keep the format")
        self.cli("decision", "Use a new format", "--replaces", "D1")
        text = (project / "AGENTS.md").read_text()
        self.assertRegex(text, r"## Decisions\n- D2 \| .*Replaces D1\. Use a new format\n\n## Rules\n- R1 \| .* \| Use metric units\n$")
        self.assertIn("Keep the format", (project / "log.md").read_text())
        self.cli("rule", "project", "--remove", "R1")
        self.assertNotIn("metric", (project / "AGENTS.md").read_text())
        (project / "AGENTS.md").write_text("# demo\n\n## Rules\n- R4 | x | y\n")
        self.cli("decision", "Add the part")
        self.assertRegex((project / "AGENTS.md").read_text(), r"- R4 \| x \| y\n\n## Decisions\n- D2 \|")
        self.assertEqual(subprocess.run(["git", "-C", str(project), "status", "--porcelain", "log.md", "AGENTS.md"], capture_output=True, text=True).stdout, "")

    def test_private_rules(self):
        self.make_task()
        self.env["AGENTIC_CONFIG"] = str(self.home / "config.local.toml")
        f = self.home / "rules.local.md"
        for text in ("one", "two"):
            self.cli("rule", "local", text)
        self.assertEqual(f.read_text(), "# Private rules\n1. one\n2. two\n")
        f.write_text("# My rules\n1. one\n   more\n2. two\n")
        self.assertIn("more", self.cli("rule", "local", "--remove", "1"))
        self.cli("rule", "local", "--remove", "1", ok=False)
        self.cli("rule", "local", "three")
        self.assertEqual(f.read_text(), "# My rules\n2. two\n3. three\n")


class TestMemory(Base):
    """The four parts of TASK.md, log.md and the files in mem/"""

    def setUp(self):
        super().setUp()
        self.make_task()
        self.second = 0

    def text(self):
        return (self.task / "TASK.md").read_text()

    def lines(self):
        """The lines without time and session"""
        return [f"{taskfile.id_of(x)} {taskfile.text_of(x)}" for x in taskfile.lines(self.text())]

    def save(self, *changes, said="go on", **k):
        self.second += 5
        self.session(SID, [(self.second, "user", said), (self.second + 1, "assistant", "ok")])
        self.cli("pending")
        return self.apply(*changes, **k)

    def git_status(self):
        return subprocess.run(["git", "-C", str(self.task), "status", "--porcelain", "-uall", "--", "."], capture_output=True, text=True).stdout

    def test_add_remove_and_change(self):
        self.save({"add": "O", "text": "User: test it."}, {"add": "O", "text": "Agent: merge."}, {"add": "C", "text": "Chrome | does not start."})
        self.assertIn("\n# Decisions\n\n# Result\n\n# Open\n- O1 | ", self.text())
        self.save({"remove": "O1", "reason": "done: it works"}, {"add": "O", "text": "Agent: fix it.", "before": "O2"}, {"change": "O2", "text": "User: merge."},
                  {"add": "D", "text": "Use zip."})
        self.assertEqual(self.lines(), ["D1 Use zip.", "O3 Agent: fix it.", "O2 User: merge.", "C1 Chrome | does not start."])
        log = (self.task / "log.md").read_text()
        self.assertRegex(log, r"- O1 \| .* \| User: test it\.\n  - 2026-\S+ \S+ \| 11111111 \| done: it works\n- O2 \| .*Agent: merge\.\n  - .*changed")
        self.save({"remove": "O2", "reason": "x"}, {"remove": "O3", "reason": "x"})
        self.save({"add": "O", "text": "Agent: go."})
        self.assertIn("O4 Agent: go.", self.lines(), "an ID is not used again")
        before = self.text()
        for bad in ({"remove": "D1", "reason": "x"}, {"remove": "O4"}, {"change": "C1", "text": "x"}, {"remove": "", "reason": "x"}):
            self.save(bad, ok=False)
        self.assertEqual(self.text(), before)

    def test_every_markdown_file_is_named(self):
        for name in ("outputs/a.md", "outputs/check/b.md", "mem/K_c.md", "outputs/page.png"):
            (self.task / name).parent.mkdir(exist_ok=True)
            (self.task / name).write_text("# T\n")
        out = self.save({"add": "F", "text": "outputs/a.md: x"}, ok=False)
        self.assertIn("mem/K_c.md, outputs/check/b.md", out)
        self.assertNotIn("page.png", out)
        self.assertEqual(self.lines(), [])
        self.assertIn("mem/K_c.md, outputs/a.md, outputs/check/b.md", self.cli("pending"))
        self.apply({"add": "F", "text": "~/other/outputs/a.md and outputs/a.md.bak"}, ok=False)
        self.apply({"add": "F", "text": "outputs/a.md, the tests in outputs/check/, and mem/K_c.md."})
        self.assertEqual(self.git_status().split(), ["??", "tasks/one/outputs/a.md", "??", "tasks/one/outputs/check/b.md", "??", "tasks/one/outputs/page.png"])

    def test_add_during_the_work(self):
        self.session(SID, [(1, "user", "find it"), (2, "assistant", "found")])
        self.env["CLAUDE_CODE_SESSION_ID"] = SID
        self.cli("pending")
        self.assertIn("C1 |", self.cli("add", "C", "It is slow."))
        self.assertRegex(self.text(), r"- C1 \| \S+ \S+ \| 11111111 \| It is slow\.")
        self.cli("remove", "C1", "fast now")
        self.assertRegex((self.task / "log.md").read_text(), r"It is slow\.\n  - .* \| 11111111 \| fast now")
        self.cli("add", "D", "Use zip.", ok=False)
        self.cli("remove", "C1", "again", ok=False)
        self.assertIn("find it", self.cli("pending"), "the session is not saved by this")
        self.assertEqual(self.git_status(), "")

    def test_a_moved_file(self):
        (self.task / "mem/K_a.md").write_text("# Zip is fast\n")
        self.save({"add": "F", "text": "mem/K_a.md: zip is fast."}, {"add": "O", "text": "User: read mem/K_a.md."})
        shared = self.home / "data/agentic-code/mem"
        shared.mkdir(parents=True)
        for folder, path in ((self.home / "projects/demo/mem", "../../mem/K_a.md"), (shared, "~/data/agentic-code/mem/K_a.md"), (self.task / "mem", "mem/K_a.md")):
            old = next(p for p in (self.task / "mem/K_a.md", self.home / "projects/demo/mem/K_a.md", shared / "K_a.md") if p.exists())
            old.rename(folder / "K_a.md")
            self.assertEqual("K_a.md: Zip is fast" in self.hook("start", "rules"), folder != self.task / "mem")
            self.save()
            self.assertEqual(self.lines(), [f"F1 {path}: zip is fast.", f"O1 User: read {path}."])
            self.assertEqual(self.git_status(), "", "the move is committed")
        self.assertEqual(subprocess.run(["git", "-C", str(self.home / "projects/demo"), "status", "--porcelain"], capture_output=True, text=True).stdout, "")

    def test_the_old_form(self):
        f = self.task / "TASK.md"
        old = ("- D1 | 2026-12-01 10:00 | aaaaaaaa | Use zip.\n- S1 | 2026-12-01 10:01 | aaaaaaaa | Old state.\n"
               "- D2 | 2026-12-01 10:02 | aaaaaaaa | By CoS. Replaces D1. Use tar.\n- S2 | 2026-12-01 10:03 | aaaaaaaa | New state.\n")
        f.write_text("# Goal\nFix it\n\n# Log\n" + old)
        (self.task / "candidates.md").write_text("# Candidates\n- K1 | 2026-12-01 10:00 | aaaaaaaa | Fact.\n- P1 | 2026-12-01 10:00 | aaaaaaaa | Steps.\n"
                                                 "  - K1 result | 2026-12-02 10:00 | rejected\n")
        self.assertIn("one: Open (1): New state.", self.run_script("bin/p", "status"))
        self.assertIn("Old state.", self.hook("start", "task"))
        copy = {x.name: x.read_text() for x in (f, self.task / "candidates.md")}
        self.save({"add": "F", "text": "It works."})
        self.assertEqual(self.lines(), ["D2 By CoS. Replaces D1. Use tar.", "F1 It works.", "O1 New state.", "C1 Steps."])
        log = (self.task / "log.md").read_text()
        for part in (old, "K1 | 2026-12-01 10:00 | aaaaaaaa | Fact.", "K1 result"):
            self.assertIn(part, log)
        self.assertFalse((self.task / "candidates.md").exists())
        self.assertEqual(self.git_status(), "")
        self.assertIn("already has the new form", self.cli("convert", stdin='{"changes": []}', ok=False))
        for name, text in copy.items():
            (self.task / name).write_text(text)
        self.assertIn("4 changes made", self.cli("convert", stdin=json.dumps({"changes": [
            {"remove": "D2", "reason": "repeats the goal"}, {"remove": "O1", "reason": "nothing is open"}, {"remove": "C1", "reason": "not needed"},
            {"add": "F", "text": "Tar works.", "session": "aaaaaaaa", "ts": "2026-12-01T10:03:00Z"}]})))
        self.assertEqual(self.lines(), ["F1 Tar works."])


class TestSave(Base):
    """Saving per session, by a background agent, and who decided"""

    def answer(self, name, *changes):
        (self.home / f"answer-{name}").write_text("Here it is:\n" + json.dumps({"changes": list(changes)}))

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
        self.cli("apply", stdin='{"changes": [{"add": "F", "text": "from two"}]}')
        self.env["CLAUDE_CODE_SESSION_ID"] = SID
        self.cli("apply", stdin='{"changes": [{"add": "F", "text": "from one"}]}')
        self.assertRegex(self.text(), r"F1 .*66666666 \| from two\n- F2 .*11111111 \| from one")
        self.assertIn("NOTHING NEW", self.cli("pending", "--all"))

    def test_background_save(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "ok")])
        self.env["HERDR_PANE_ID"] = "w1:p1"
        self.assertIn("NOT SAVED", self.cli("save", ok=False))
        self.assertEqual(self.text().count("- D"), 0)
        self.answer("codex", {"add": "D", "text": "Use zip.", "ts": "2026-12-01 03:00", "session": SID[:8]})
        out = self.cli("save", SID[:8])
        self.assertIn("1 changes", out)
        self.assertIn("| Use zip.", out)
        self.assertRegex(self.text(), r"- D1 \| 2026-1\d-\d\d \d\d:00 \| 11111111 \| Use zip\.", "a wrong time is replaced")
        self.assertIn("USER: use zip", (self.home / "prompt-codex").read_text())
        self.assertNotIn("HERDR_PANE_ID", (self.home / "env-codex").read_text())
        self.assertEqual(self.cli("save").strip(), "DONE")

    def test_background_save_refuses_bad_answers(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        (self.home / "answer-claude").write_text("I cannot do that")
        self.answer("codex", {"add": "D", "text": "x", "replaces": "D7"})
        self.assertIn("D7 is not in the file", self.cli("save", ok=False))
        self.assertIn("use zip", self.cli("pending"))

    def test_older_session_is_saved_first(self):
        self.make_task()
        self.session(SID, [(30, "user", "newer")])
        self.session(SID2, [(1, "user", "older")])
        self.answer("claude", {"add": "F", "text": "state"})
        self.cli("save")
        self.assertRegex(self.text(), r"F1 .*66666666.*\n- F2 .*11111111")

    def test_only_one_save_wins(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        self.cli("pending")
        self.answer("claude", {"add": "D", "text": "Use zip."})
        self.cli("save")
        self.assertIn("in the meantime", self.cli("apply", stdin='{"changes": [{"add": "D", "text": "Again."}]}', ok=False))
        self.assertNotIn("Again", self.text())

    def test_the_cos_replaces_a_decision_only_with_the_words_of_the_user(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        self.cli("pending")
        self.cli("apply", stdin='{"changes": [{"add": "D", "text": "Use zip."}]}')
        self.session(SID, [(5, "user", "[from CoS] use tar"), (6, "assistant", "ok")])
        self.assertIn("COS: [from CoS] use tar", self.cli("pending"))
        tar = {"add": "D", "text": "Use tar.", "replaces": "D1"}
        for words in ({}, {"user_words": " "}):
            self.assertIn("exact words of the user", self.cli("apply", stdin=json.dumps({"changes": [{**tar, **words}]}), ok=False))
        self.cli("apply", stdin=json.dumps({"changes": [{**tar, "user_words": "yes, tar"}]}))
        self.assertIn('| By CoS. Replaces D1. The user said: "yes, tar". Use tar.', self.text())
        self.assertNotIn("Use zip.", self.text())
        self.session(SID, [(7, "user", "[from CoS] use cab")])
        self.cli("pending")
        again = {"add": "D", "text": "Use cab.", "replaces": "D2"}
        self.assertIn("exact words", self.cli("apply", stdin=json.dumps({"changes": [again]}), ok=False), "the same for a decision of the CoS")
        self.session(SID, [(9, "user", "name it b.zip")])
        self.cli("pending")
        self.cli("apply", stdin=json.dumps({"changes": [{**again, "text": "Name it b.zip."}]}))
        self.assertIn("| Replaces D2. Name it b.zip.", self.text())

    def subagent(self, name, *rows):
        """rows: (second, role, text, uses a tool after it). A native log of a subagent of SID."""
        d = self.home / ".claude/projects/x" / SID / "subagents"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"agent-{name}.jsonl", "w") as f:
            for sec, role, text, tool in rows:
                content = text if role == "user" else [{"type": "text", "text": text}] + ([{"type": "tool_use", "id": "t", "name": "Read", "input": {}}] if tool else [])
                f.write(json.dumps({"type": role, "uuid": f"{name}{sec}", "timestamp": f"2026-12-01T10:00:{sec:02d}Z",
                                    "message": {"id": f"{name}{sec}", "content": content}}) + "\n")
            f.write('{"type": "assis')

    def test_background_save_with_a_file_and_reports(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (9, "assistant", "ok")])
        self.subagent("a", (2, "user", "look", False), (3, "assistant", "I look now", True), (4, "assistant", "Zip is fast", False),
                      (5, "user", "look again", False), (6, "assistant", "Very fast", False))
        self.subagent("b", (2, "user", "look", False), (4, "assistant", "Tar is slow", False))
        (self.task / "outputs/r.md").write_text("# R\n")
        file = {"file": "mem/K_zip.md", "text": "# Zip is fast\n\nBecause."}
        lines = [{"add": "F", "text": "mem/K_zip.md: zip is fast."}, {"add": "F", "text": "outputs/r.md: R."}]
        for bad in ([file, lines[0]], [*lines], [file, lines[1]], [{**file, "file": "outputs/K_zip.md"}, *lines], [{**file, "file": "mem/../K_zip.md"}, *lines]):
            self.answer("claude", *bad)
            self.assertIn("NOT SAVED", self.cli("save", ok=False))
        self.assertEqual(list((self.task / "mem").glob("*.md")), [])
        self.answer("claude", file, *lines)
        self.assertIn("mem/K_zip.md: zip is fast.", self.cli("save", SID[:8]))
        self.assertEqual((self.task / "mem/K_zip.md").read_text(), "# Zip is fast\n\nBecause.\n")
        prompt = (self.home / "prompt-claude").read_text()
        for want in ("SUBAGENT: Zip is fast", "SUBAGENT: Very fast", "SUBAGENT: Tar is slow", "needs an F line: outputs/r.md"):
            self.assertIn(want, prompt)
        self.assertNotIn("I look now", prompt)
        self.session(SID, [(20, "user", "more")])
        self.answer("claude", file)
        self.assertIn("exists already", self.cli("save", ok=False))

    def test_own_session_does_not_get_its_reports(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (9, "assistant", "ok")])
        self.subagent("a", (4, "assistant", "Zip is fast", False))
        self.env["CLAUDE_CODE_SESSION_ID"] = SID
        self.assertNotIn("SUBAGENT", self.cli("pending"))
        self.env["CLAUDE_CODE_SESSION_ID"] = SID2
        self.assertIn("SUBAGENT: Zip is fast", self.cli("pending", "--all"))

    def test_end_of_a_session_starts_the_save(self):
        self.make_task()
        self.session(SID, [(1, "user", "use zip")])
        self.answer("claude", {"add": "D", "text": "Use zip."})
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
        web = self.home / "data/agentic-code/web"
        web.mkdir()
        (web / "terminals.json").write_text(json.dumps({"w1:p1": {"claude": [SID, ""]}}))
        herdr = self.home / "fake/herdr"
        herdr.write_text("""#!/bin/sh\necho '{"result": {"agents": []}}'\n""")
        herdr.chmod(0o755)
        self.answer("claude", {"add": "F", "text": "It crashed."})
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
        self.cli("apply", stdin='{"changes": []}')
        self.session(SID, [(5, "user", "<command-message>task-update</command-message>"), (6, "assistant", "Finished.")])
        self.cli("pending")
        self.assertNotIn("task.py save", self.hook("start", "task", sid=SID2))

    def test_long_task(self):
        self.make_task()
        f = self.task / "TASK.md"
        text = f.read_text()
        f.write_text(text + "- C1 | 2026-12-01 10:00 | " + "y" * 8000 + "\n")
        self.assertIn("yyy", self.hook("start", "task"))
        f.write_text(text + "- C1 | 2026-12-01 10:00 | " + "y" * 9500 + "\n")
        t = self.hook("start", "task")
        self.assertIn(f"Read it completely now, before other work: {f}", t)
        self.assertNotIn("yyy", t)

    def test_titles_of_shared_files(self):
        self.make_task()
        self.assertNotIn("Knowledge (K_)", self.hook("start", "rules"))
        shared = self.home / "data/agentic-code/mem"
        shared.mkdir(parents=True)
        (shared / "S_login.md").write_text("\n# How to log in\n\nSecond line\n")
        (self.home / "projects/demo/mem/K_zip.md").write_text("Zip is fast\n")
        out = self.hook("start", "rules")
        self.assertIn("- S_login.md: How to log in", out)
        self.assertIn("- K_zip.md: Zip is fast", out)
        self.assertNotIn("Second line", out)
        for i in range(200):
            (shared / f"K_{i}.md").write_text(f"# {'x' * 100}\n")
        out = self.hook("start", "rules")
        self.assertIn(f"Read the first line of each file in this folder now: {shared}", out)
        self.assertLessEqual(len(out), 9500)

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
