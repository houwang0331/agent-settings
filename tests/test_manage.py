import json
import shutil

import test_sessions
from test_tasks import SID, SID2

FAKE = test_sessions.FAKE.replace('''elif a[1] != "get":
    log()
''', '''elif a[1] == "close":
    log()
elif a[1] != "get":
    log()
    if a[1] == "prompt" and a[3] == "/exit" and not (here / "stays").exists():
        left = [x for x in json.loads((here / "agents").read_text()) if x["pane_id"] != a[2]]
        (here / "agents").write_text(json.dumps(left))
''').replace('("w1:p1", "w1:p2")', '("w1:p1", "w1:p2", "w1:p9")')


class ManageBase(test_sessions.PageBase):
    agents = test_sessions.TestSessions.agents
    screen = test_sessions.TestSessions.screen

    def setUp(self):
        super().setUp()
        fake = self.home / "herdr"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.env.update(HERDR_BIN_PATH=str(fake), HERDR_START_SECONDS="0.5", AGENTIC_POLL_SECONDS="0.05", AGENTIC_QUIET_SECONDS="0.2", AGENTIC_NO_WATCH="1")
        self.agents(("w1:p1", "claude", "idle"))
        self.screen("")
        self.make_task()
        self.session(SID, [(1, "user", "use zip"), (2, "assistant", "ok")])
        self.cli("pending")
        self.link("w1:p1", SID)

    def link(self, *pairs):
        d = self.home / "data/agentic-code/cards"
        d.mkdir(parents=True, exist_ok=True)
        (d / "terminals.json").write_text(json.dumps({p: {"claude": [s, "2026-12-01T10:00:00Z"]} for p, s in zip(pairs[::2], pairs[1::2])}))

    def answer(self):
        (self.home / "answer-claude").write_text('{"entries": [{"type": "S", "text": "Zip works."}]}')

    def p(self, *args, **k):
        return self.run_script("bin/p", *args, **k)

    def calls(self):
        f = self.home / "log"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


class TestManage(ManageBase):
    def test_status(self):
        d = self.home / "data/agentic-code/context"
        d.mkdir(parents=True)
        (d / f"{SID}.json").write_text('{"used": 90, "size": 100}')
        out = self.p("status")
        self.assertIn("one: Goal: Fix it", out)
        self.assertIn("11111111 | Claude Code | idle | context 90% (replace it) | not saved", out)

    def test_status_on_a_new_machine(self):
        shutil.rmtree(self.home / "data/agentic-code/cards")
        self.assertIn("one: Goal: Fix it", self.p("status"))

    def test_end_saves_first(self):
        self.assertIn("The state is not saved", self.p("end", "demo", "one", ok=False))
        self.assertNotIn("/exit", str(self.calls()))
        self.answer()
        self.assertIn("Saved and ended: 11111111", self.p("end", SID[:8]))
        self.assertIn("Zip works.", (self.task / "TASK.md").read_text())
        self.assertEqual([c[3] for c in self.calls() if c[1] == "prompt"], ["/task-update", "/task-update", "/exit"])
        self.assertNotIn("close", str(self.calls()), "the user's own terminal stays open")
        self.assertIn("No running session", self.p("end", "demo", "one", ok=False))

    def test_end_refuses(self):
        self.answer()
        self.agents(("w1:p1", "claude", "blocked"))
        self.assertIn("waits for an answer", self.p("end", "demo", "one", ok=False))
        self.agents(("w1:p1", "claude", "working"))
        self.assertIn("still works", self.p("end", "demo", "one", "--wait", "0.1", ok=False))
        self.agents(("w1:p1", "claude", "idle"))
        self.screen("❯ half a message")
        self.assertIn("half a message", self.p("end", "demo", "one", ok=False))
        self.screen("")
        self.env["HERDR_PANE_ID"] = "w1:p1"
        self.assertIn("cannot end itself", self.p("end", "demo", "one", ok=False))
        self.assertEqual(self.calls(), [])

    def test_two_sessions_need_an_id(self):
        self.session(SID2, [(1, "user", "second")])
        self.cli("pending")
        self.agents(("w1:p1", "claude", "idle"), ("w1:p2", "claude", "idle"))
        self.link("w1:p1", SID, "w1:p2", SID2)
        out = self.p("end", "demo", "one", ok=False)
        self.assertIn("2 running sessions", out)
        self.assertIn(SID2[:8], out)
        self.assertEqual(self.calls(), [])

    def test_replace(self):
        self.answer()
        self.assertIn("The new session is in terminal w1:p1", self.p("replace", "demo", "one", "--agent", "codex"))
        run = next(c for c in self.calls() if c[:2] == ["pane", "run"])[3]
        self.assertIn("task demo one --agent codex --message-file", run)
        out = self.p("task", "demo", "one", "--no-open", "--message-file", run.split()[-1])
        self.assertIn("'[from script] Continue this task.", out)

    def test_tab(self):
        out = self.p("task", "demo", "one", "--tab", "Go", ok=False)
        self.assertIn("already runs in this task (11111111)", out)
        self.env["CLAUDE_CODE_SESSION_ID"] = SID2
        self.p("task", "demo", "one", "--tab", "Review it; then 'stop'", "--no-code")
        run = next(c for c in self.calls() if c[:2] == ["pane", "run"])[3]
        self.assertIn("--no-code --message-file", run)
        out = self.p("task", "demo", "one", "--no-open", "--message-file", run.split()[-1])
        self.assertIn("claude '[from CoS] Review it; then '\"'\"'stop'\"'\"'' --model", out)

    def test_ask(self):
        (self.home / "answer-claude").write_text("Because of D1.")
        self.assertEqual(self.p("ask", "Why zip?").strip(), "Because of D1.")
        prompt = (self.home / "prompt-claude").read_text()
        self.assertIn("demo/tasks/one |", prompt)
        self.assertIn("Why zip?", prompt)
