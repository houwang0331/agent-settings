import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import test_sessions
from test_tasks import REPO, SID, SID2

FAKE = test_sessions.FAKE.replace('''elif a[1] != "get":
    log()
''', '''elif a[1] == "close":
    log()
elif a[1] != "get":
    log()
    rows = json.loads((here / "agents").read_text())
    if a[1] == "send-keys" and a[3] == "esc" and not (here / "stays").exists():  # Esc stops the work, or ends an agent that asks about trust
        for x in rows:
            x["agent_status"] = "idle" if x["pane_id"] == a[2] else x["agent_status"]
        (here / "agents").write_text(json.dumps([x for x in rows if x["pane_id"] != a[2] or not (here / "trust").exists()]))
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
        self.env.update(HERDR_BIN_PATH=str(fake), HERDR_START_SECONDS="0.5", AGENTIC_POLL_SECONDS="0.05", AGENTIC_QUIET_SECONDS="0.2", AGENTIC_STOP_SECONDS="0.1", AGENTIC_NO_WATCH="1")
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
        self.assertIn("11111111 | Claude Code | waits for your reply | context 90% (replace it) | not saved", out)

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
        self.assertIn("2 open sessions", out)
        self.assertIn(SID2[:8], out)
        self.assertEqual(self.calls(), [])

    def test_replace(self):
        self.answer()
        self.assertIn("The new session is in terminal w1:p1", self.p("replace", "demo", "one", "--agent", "codex"))
        run = next(c for c in self.calls() if c[:2] == ["pane", "run"])[3]
        self.assertIn("task demo one --agent codex --message-file", run)
        out = self.p("task", "demo", "one", "--no-open", "--message-file", run.split()[-1])
        self.assertIn("'[from script] Continue this task.", out)

    # ---- sessions that stopped, and the buttons of the page

    def crash(self, sid=SID, **record):
        self.agents()
        f = self.home / "data/agentic-code/cards/stopped.json"
        f.write_text(json.dumps({sid: {"project": "demo", "task": "one", "agent": "Claude Code", "at": "2026-12-01T11:00:00Z", **record}}))
        return f

    def runs(self):
        return [c[3] for c in self.calls() if c[:2] == ["pane", "run"]]

    def test_end_a_stopped_session(self):
        f = self.crash()
        self.assertIn("The state is not saved", self.p("end", SID[:8], ok=False))
        self.assertIn(SID, f.read_text(), "it stays in the list")
        self.answer()
        self.assertIn("Saved and ended: 11111111", self.p("end", SID[:8]))
        self.assertIn("Zip works.", (self.task / "TASK.md").read_text())
        self.assertEqual(f.read_text().strip(), "{}")
        self.assertEqual(self.calls(), [])
        self.assertTrue(list((self.home / "data/agentic-code/session-history").glob(f"normalized/*/*{SID}*")), "the history stays")

    def test_end_a_session_that_stopped_in_its_first_turn(self):
        """The history does not have it, so it must not count as saved."""
        self.session(SID2, [(1, "user", "use tar")])
        f = self.task / "sessions.json"  # written here, because the start hook also saves the history in the background
        f.write_text(json.dumps({**json.loads(f.read_text()), SID2: {"tool": "claude", "start": "2026-12-01T10:00:00Z", "end": "", "processed_until": ""}}))
        self.crash(SID2)
        self.assertIn("The state is not saved", self.p("end", SID2[:8], ok=False))
        self.answer()
        self.p("end", SID2[:8])
        self.assertIn(f"| {SID2[:8]} | Zip works.", (self.task / "TASK.md").read_text())

    def test_replace_a_stopped_session(self):
        f = self.crash()
        self.assertIn("The state is not saved", self.p("replace", "demo", "one", ok=False))
        self.assertEqual(self.runs(), [])
        self.answer()
        self.assertIn("The new session is in terminal w1:p2", self.p("replace", "demo", "one"))
        self.assertIn("task demo one --agent claude --message-file", self.runs()[0])
        self.assertEqual(f.read_text().strip(), "{}")
        self.assertIn("No running session", self.p("replace", "demo", "one", ok=False))
        self.assertEqual(len(self.runs()), 1)

    def test_a_replacement_that_does_not_start(self):
        self.crash()
        self.answer()
        (self.home / "broken").touch()
        self.assertIn("the new one did not start", self.p("replace", "demo", "one", ok=False))
        self.assertRegex(self.p("status"), "not started. No agent could get this work: .from script. Continue this task")

    def test_work_that_no_agent_got(self):
        f = self.crash("abcd1234", agent="", work="[from CoS] Fix it", reason="x", start="codex", no_code=True)
        self.p("replace", "abcd1234")
        self.assertIn("task demo one --agent codex --no-code --message-file", self.runs()[0])
        self.assertIn("[from CoS] Fix it", self.p("task", "demo", "one", "--no-open", "--message-file", self.runs()[0].split()[-1]))
        self.assertEqual(f.read_text().strip(), "{}")
        f = self.crash("abcd1234", agent="", work="[from CoS] Fix it", reason="x")
        self.p("end", "abcd1234")
        self.assertEqual((f.read_text().strip(), len(self.runs())), ("{}", 1))

    def test_stop_the_work(self):
        for status in ("working", "blocked"):
            with self.subTest(status):
                (self.home / "log").unlink(missing_ok=True)
                self.agents(("w1:p1", "claude", status))
                self.assertIn("The state is not saved", self.p("end", "demo", "one", "--stop", ok=False))
                self.assertEqual([c[1:] for c in self.calls()], [["send-keys", "w1:p1", "esc"], ["prompt", "w1:p1", "/task-update"]])
        (self.home / "stays").touch()
        self.agents(("w1:p1", "claude", "working"))
        self.assertIn("did not stop", self.p("end", "demo", "one", "--stop", ok=False))

    def test_an_agent_that_asks_about_trust(self):
        """It never got its first message, so the new agent gets it. Nothing presses Enter."""
        self.agents(("w1:p2", "claude", "blocked"))
        (self.home / "data/agentic-code/cards/starts.json").write_text(json.dumps({"w1:p2": {"at": "2026-12-01T11:00:00Z", "message": "[from CoS] Fix it", "no_code": True}}))
        (self.home / "trust").touch()
        self.p("replace", "w1:p2", "--stop")
        self.assertIn("--no-code --message-file", self.runs()[0])
        self.assertIn("[from CoS] Fix it", self.p("task", "demo", "one", "--no-open", "--message-file", self.runs()[0].split()[-1]))
        self.assertEqual([c[1:] for c in self.calls() if c[0] == "agent"], [["send-keys", "w1:p2", "esc"]])

    def test_the_buttons_of_the_page(self):
        mine = self.env
        self.env = {**mine, "HERDR_PANE_ID": "w1:p1", "CLAUDE_CODE_SESSION_ID": SID}  # the hook of an agent starts the server
        self.run_script("bin/page.py", "open")
        self.env = mine
        watch = lambda: json.loads(self.http("/api/watch?")[1])["list"]
        def done():
            end = time.time() + 15
            while any(s["action"] for s in watch()["sessions"]) and time.time() < end:
                time.sleep(0.05)
            return watch()
        self.assertEqual(self.http(f"/api/sessions/{SID}/end", {"x": 1})[0], 200)
        found = done()["sessions"][0]
        self.assertEqual((found["pane"], found["action"]), ("w1:p1", ""))
        self.assertIn("The state is not saved", found["problem"])
        self.answer()
        with ThreadPoolExecutor(4) as taps:
            codes = sorted(taps.map(lambda _: self.http(f"/api/sessions/{SID}/replace", {"x": 1})[0], range(4)))
        self.assertEqual(codes, [200, 409, 409, 409])
        self.assertEqual(done()["next"], {SID: "w1:p1"})
        self.assertEqual(len(self.runs()), 1)
        self.crash()
        self.assertEqual(self.http(f"/api/sessions/{SID}/end", {"x": 1})[0], 200)
        self.assertFalse([s for s in done()["sessions"] if s["needs"]])
        self.assertEqual(self.http(f"/api/sessions/{SID}/end", {"x": 1})[0], 409)

    def test_two_programs_at_the_same_time(self):
        """The page and the script can replace the same session at the same moment."""
        self.crash()
        self.answer()
        with ThreadPoolExecutor(3) as programs:
            out = list(programs.map(lambda _: subprocess.run([sys.executable, str(REPO / "bin/p"), "replace", SID[:8]], env=self.env, capture_output=True, text=True), range(3)))
        self.assertEqual(sorted(r.returncode for r in out), [0, 1, 1], [r.stderr for r in out])
        self.assertEqual(len(self.runs()), 1)

    def test_a_new_session_in_the_same_terminal(self):
        """The first program replaced the session after the second one found it. The new session must not be ended."""
        code = "import sys, manage as M, sessionlib as S; s = {**S.listing()['sessions'][0], 'id': '%s'}; M.end(s, 1)" % SID2
        r = subprocess.run([sys.executable, "-c", code], env={**self.env, "PYTHONPATH": str(REPO / "lib")}, capture_output=True, text=True)
        self.assertIn("This session is not open any more", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_the_page_does_not_end_the_cos(self):
        self.p("cos", "--no-open")
        rows = [{"pane_id": "w1:p1", "agent": "claude", "agent_status": "idle", "terminal_title_stripped": "x", "cwd": str(self.home / "projects/cos")}]
        (self.home / "agents").write_text(json.dumps(rows))
        self.link("w1:p1", "99999999-2222-3333-4444-555555555555")
        self.run_script("bin/page.py", "open")
        self.assertEqual(self.http("/api/sessions/99999999-2222-3333-4444-555555555555/end", {"x": 1})[0], 409)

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
