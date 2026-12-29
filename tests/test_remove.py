import json

from test_manage import ManageBase
from test_tasks import SID, SID2

ONE = ["demo", "one"]


class TestRemove(ManageBase):
    """The "−" of the page: a task leaves the list of sessions until a session of it starts."""

    def setUp(self):
        super().setUp()
        self.web = self.home / "data/agentic-code/web"
        self.run_script("bin/page.py", "open")

    def tasks(self):
        return json.loads(self.http("/api/watch")[1])["list"]["tasks"]

    def remove(self, project="demo", task="one", **k):
        code, text, _ = self.http("/api/tasks/remove", {"project": project, "task": task}, **k)
        return code, json.loads(text)

    def removed(self):
        self.agents()
        self.assertEqual(self.remove()[0], 200)
        self.assertNotIn(ONE, self.tasks())

    def hook(self, script, event, sid=SID, *args, **env):
        old, self.env = self.env, {**self.env, **env}
        self.run_script(script, *args, "--tool", "claude", stdin=json.dumps({"session_id": sid, "cwd": str(self.task), "hook_event_name": event}))
        self.env = old
        self.assertFalse((self.home / "data/agentic-code/hook-errors.log").exists())

    def watch(self):
        self.assertNotIn("Traceback", self.run_script("bin/watch.py", "--once"))

    def test_only_the_list_of_sessions_changes(self):
        self.agents()
        self.assertIn(ONE, self.tasks())
        code, answer = self.remove()
        self.assertEqual((code, ONE in answer["list"]["tasks"]), (200, False))
        self.assertIn("  one:", self.p("status"))
        self.assertIn("  one:", self.p("status", "--all"))
        self.assertTrue((self.task / "TASK.md").is_file())
        files = json.loads(self.http("/api/pages")[1])
        self.assertIn(ONE, files["tasks"])
        self.assertIn("TASK.md", [f["title"] for f in files["pages"]])
        self.run_script("bin/page.py", "stop")
        self.run_script("bin/page.py", "open")
        self.assertNotIn(ONE, self.tasks(), "a restart of the server keeps it")

    def test_a_project_without_a_task_in_the_list(self):
        self.run_script("bin/p", "task", "demo", "two", "--goal", "Go", "--no-open")
        self.run_script("bin/p", "project", "empty")
        self.agents()
        self.assertEqual(self.tasks(), [ONE, ["demo", "two"]], "a new project without a task is not in the list")
        self.remove()
        self.assertIn("demo", [p for p, _ in self.tasks()], "it still has a task")
        self.remove(task="two")
        self.assertNotIn("demo", [p for p, _ in self.tasks()])
        status = self.p("status")
        self.assertTrue("demo:" in status and "empty:" in status)
        self.hook("hooks/page_hook.py", "SessionStart")
        self.assertIn(ONE, self.tasks())

    def test_a_task_with_an_open_session_stays(self):
        for status in ("idle", "working", "blocked"):
            self.agents(("w1:p1", "claude", status))
            code, answer = self.remove()
            self.assertEqual((code, "runs or needs you" in answer["error"]), (409, True))
        self.agents()
        (self.web / "stopped.json").write_text(json.dumps({SID: {"project": "demo", "task": "one", "agent": "Claude Code", "at": "2099-01-01T00:00:00Z"}}))
        self.assertEqual(self.remove()[0], 409, "a session that stopped without a normal end needs the user")
        self.assertIn(ONE, self.tasks())
        self.assertFalse((self.web / "removed.json").exists())

    def test_not_without_herdr(self):
        """Then nobody knows if a session of the task runs."""
        (self.home / "herdr").unlink()
        code, answer = self.remove()
        self.assertEqual((code, "cannot see the running sessions" in answer["error"]), (409, True))

    def test_refused(self):
        self.agents()
        for project, task in (("demo", "two"), ("../demo", "one"), ("cos", "cos"), ("demo", 1), ("demo", None)):
            self.assertIn(self.remove(project, task)[0], (400, 409))
        self.assertEqual(self.remove(token=False)[0], 403)
        self.assertFalse((self.web / "removed.json").exists())

    def test_a_late_save_does_not_bring_it_back(self):
        self.removed()
        with open(self.task / "TASK.md", "a") as f:
            f.write("- S1 | 2026-12-28 10:00 | Saved late\n")
        self.hook("hooks/task_hook.py", "SessionEnd", SID, "record")
        self.hook("hooks/page_hook.py", "Stop")
        self.watch()
        self.assertNotIn(ONE, self.tasks())

    def test_a_new_or_old_session_brings_it_back(self):
        for sid in (SID2, SID):
            with self.subTest(sid=sid):
                self.removed()
                self.hook("hooks/page_hook.py", "SessionStart", sid, CLAUDE_CODE_SESSION_ATTENDED="0")
                self.assertNotIn(ONE, self.tasks(), "an agent started this session for itself")
                self.hook("hooks/page_hook.py", "SessionStart", sid)
                self.assertIn(ONE, self.tasks(), "it stays in the list after this session ends")

    def test_an_agent_without_hooks_brings_it_back(self):
        self.removed()
        self.agents(("w1:p3", "pi", "idle"))
        self.assertIn(ONE, self.tasks(), "a task with an open session is always in the list")
        self.watch()
        self.agents()
        self.assertIn(ONE, self.tasks())

    def test_a_removal_after_the_look_of_the_watcher_stays(self):
        self.removed()
        (self.web / "removed.json").write_text(json.dumps({"demo/one": "2099-01-01T00:00:00Z"}))
        self.agents(("w1:p1", "claude", "idle"))
        self.watch()
        self.agents()
        self.assertNotIn(ONE, self.tasks())
