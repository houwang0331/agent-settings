import json
import subprocess
import sys
import time
from datetime import datetime, timezone

import test_manage
from test_tasks import REPO, SID, SID2

COS = "99999999-2222-3333-4444-555555555555"
COVERED = "\n\nThe user may not have replied to your last answer. If it had an open question, ask it again at the end of your next answer."


def ago(minutes):
    return datetime.fromtimestamp(time.time() - minutes * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class TestCos(test_manage.ManageBase):
    """The task demo/one runs in w1:p1, and the CoS in w1:p9."""

    def setUp(self):
        super().setUp()
        self.p("cos", "--no-open")
        self.cos = self.home / "projects/cos"
        self.data = self.home / "data/agentic-code"
        (self.data / "watch").mkdir(exist_ok=True)
        self.state(round=ago(600))
        self.talk(COS, (300, "user", "hello"), cwd=self.cos)
        self.run_script("hooks/task_hook.py", "record", "--tool", "claude", stdin=json.dumps({"session_id": COS, "cwd": str(self.cos)}))
        self.cli("pending")  # saves the session history
        self.live()
        self.link("w1:p1", SID, "w1:p9", COS)

    def live(self, one="idle", cos="idle", *more):
        self.agents(*filter(None, [one and ("w1:p1", "claude", one), cos and ("w1:p9", "claude", cos), *more]))

    def state(self, **values):
        f = self.data / "watch/state.json"
        f.write_text(json.dumps({**(json.loads(f.read_text()) if f.exists() else {}), **values}))

    def talk(self, sid, *lines, cwd=None):
        """lines: (minutes ago, role, text)"""
        d = self.home / ".claude/projects/x"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{sid}.jsonl", "a") as f:
            for minutes, role, text in lines:
                f.write(json.dumps({"type": role, "uuid": f"{sid}{minutes}{text[:30]}", "cwd": str(cwd or self.task), "timestamp": ago(minutes),
                                    "message": {"id": f"{minutes}", "content": text if role == "user" else [{"type": "text", "text": text}]}}) + "\n")

    def context(self, sid, used, limits=()):
        (self.data / "context").mkdir(exist_ok=True)
        (self.data / f"context/{sid}.json").write_text(json.dumps({"used": used, "size": 100, "limits": list(limits)}))

    def watch(self):
        out = self.run_script("bin/watch.py", "--once")
        self.assertNotIn("Traceback", out)
        return out

    def prompts(self, pane):
        return [c[3] for c in self.calls() if c[:2] == ["agent", "prompt"] and c[2] == pane]

    def wait_for(self, test):
        end = time.time() + 8
        while not test() and time.time() < end:
            time.sleep(0.05)
        self.assertTrue(test())

    def test_folder_and_start_hook(self):
        self.assertEqual({f.name for f in self.cos.iterdir()} - {".git", ".task.lock"},
                         {"AGENTS.md", "CLAUDE.md", "TASK.md", "RULES.md", "candidates.md", "sessions.json", ".gitignore", "outputs"})
        rules = self.hook("start", "rules", cwd=self.cos, sid=COS)
        self.assertIn("You are the CoS (chief of staff)", rules)
        self.assertNotIn("too long", rules)
        self.env["AGENTIC_NO_CODE"] = "1"
        text = self.hook("start", "task", cwd=self.cos, sid=COS)
        self.assertIn("one: Goal: Fix it", text)
        self.assertNotIn("may not change code", text)
        self.assertTrue(self.guard("Write", file_path=str(self.home / "wt/app/x.py")), "the CoS changes no code")

    def test_cos_moves_the_view_if_it_runs(self):
        self.assertIn("runs in terminal w1:p9", self.p("cos"))
        self.assertIn(["agent", "focus", "w1:p9"], self.calls())
        self.p("show", "demo", "one")
        self.assertIn(["agent", "focus", "w1:p1"], self.calls())
        self.live(cos="")
        self.assertIn("in a Herdr terminal", self.p("cos", ok=False))

    def started(self, minutes, message=True, pane="w1:p2"):
        (self.data / "web/starts.json").write_text(json.dumps({pane: {"at": ago(minutes), "message": message}}))

    def needs(self):
        """The words of each session that has a dot. The page and `p status` show the same."""
        code = "import json, sessionlib as S; print(json.dumps({s['id'][:8]: s['needs'] for s in S.listing()['sessions'] if s['needs']}))"
        r = subprocess.run([sys.executable, "-c", code], env={**self.env, "PYTHONPATH": str(REPO / "lib")}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        words, status = json.loads(r.stdout), self.p("status")
        self.assertIn(words.pop(COS[:8], "waits for your reply"), ("waits for your reply",))
        for word in words.values():
            self.assertIn(word, status)
        return words

    def history(self):
        self.run_script("session-history/save_sessions.py", "all")

    def end(self, sid=SID, event="SessionEnd"):
        self.run_script("hooks/task_hook.py", "record", "--tool", "claude",
                        stdin=json.dumps({"session_id": sid, "cwd": str(self.task), "hook_event_name": event}))

    def test_two_states(self):
        """It is the user's turn, or the agent works. Who gave the work, a save and reading the answer change nothing."""
        for n, who in enumerate(("", "[from CoS] ", "[from script] ", "[from script] Save the state of this session now. ")):
            with self.subTest(who):
                self.talk(SID, (50 - 10 * n, "user", who + "fix it"), (49 - 10 * n, "assistant", "FIXED"))
                self.history()
                for status, word in (("working", {}), ("idle", "waits for your reply"), ("done", "waits for your reply"), ("blocked", "waits for you"), ("unknown", {})):
                    self.live(one=status)
                    self.assertEqual(self.needs(), {SID[:8]: word} if word else {})
                    self.watch()
        self.assertEqual(self.prompts("w1:p9") + self.prompts("w1:p1"), [], "the script sends nothing to the CoS and asks for no save")

    def test_a_crash_stays_until_the_task_goes_on(self):
        for first_turn in (False, True):
            with self.subTest(first_turn=first_turn):
                sid, pane = (SID2, "w1:p2") if first_turn else (SID, "w1:p1")
                self.link(pane, sid, "w1:p9", COS)
                cos = ("w1:p9", "claude", "idle")
                self.talk(sid, (15, "user", "[from CoS] fix it"))  # in its first turn, the history does not have it yet
                self.run_script("hooks/task_hook.py", "start", "task", "--tool", "claude", stdin=json.dumps({"session_id": sid, "cwd": str(self.task)}))
                self.agents((pane, "claude", "working"), cos)
                self.watch()
                self.assertEqual(self.needs(), {})
                self.agents(cos)
                self.watch()
                self.watch()
                self.assertEqual(self.needs(), {sid[:8]: "stopped"})
                self.assertRegex(self.p("status"), rf"{sid[:8]} \| Claude Code \| stopped \| context unknown \| not saved")
                self.agents((pane, "claude", "idle"), cos)
                self.assertEqual(self.needs(), {sid[:8]: "waits for your reply"}, "the same session runs again")
                self.agents(cos)
                self.assertEqual(self.needs(), {sid[:8]: "stopped"})
                new = "77777777-2222-3333-4444-55555555555" + str(int(first_turn))
                self.run_script("hooks/task_hook.py", "start", "task", "--tool", "claude", stdin=json.dumps({"session_id": new, "cwd": str(self.task)}))
                self.assertEqual(self.needs(), {}, "a new session of the task started")
                self.watch()
                self.assertEqual((self.data / "web/stopped.json").read_text().strip(), "{}")
        self.assertEqual(self.prompts("w1:p9"), [])

    def test_a_crash_in_the_first_turn(self):
        """The session history does not have the session, so the list knows it only from stopped.json."""
        cos = ("w1:p9", "claude", "idle")
        self.link("w1:p2", SID2, "w1:p9", COS)
        self.talk(SID2, (15, "user", "[from CoS] fix it"))
        self.agents(("w1:p2", "claude", "working"), cos)
        self.watch()
        self.agents(cos)
        self.watch()
        self.assertEqual(self.needs(), {SID2[:8]: "stopped"})
        self.assertFalse(list(self.data.glob(f"session-history/normalized/*/*{SID2}*")))

    def test_a_new_session_right_after_a_crash(self):
        self.live(one="working")
        self.watch()
        time.sleep(0.01)
        self.run_script("hooks/task_hook.py", "start", "task", "--tool", "claude", stdin=json.dumps({"session_id": SID2, "cwd": str(self.task)}))
        self.live(one="")
        self.watch()
        self.assertEqual(self.needs(), {})

    def test_a_normal_end_is_no_crash(self):
        self.talk(SID, (5, "user", "Build it"), (4, "assistant", "BUILT"))
        self.watch()
        self.end()
        self.live(one="")
        self.watch()
        self.watch()
        self.assertEqual(self.needs(), {})

    def test_a_usage_limit_during_a_talk(self):
        self.talk(SID, (5, "user", "fix it"), (4, "assistant", "You've hit your session limit · resets 3pm"))
        self.assertEqual(self.needs(), {SID[:8]: "usage limit"})
        self.watch()
        self.assertEqual(self.needs(), {SID[:8]: "usage limit"})
        self.assertEqual([c for c in self.calls() if c[1] in ("run", "prompt")], [])

    def test_work_that_no_agent_could_get(self):
        self.live(one="")
        (self.home / "broken").touch()  # the new agent does not start
        (self.data / "watch/queue.json").write_text(json.dumps([{"id": "abcd1234", "at": ago(1), "project": "demo", "task": "one", "message": "[from CoS] Next"}]))
        self.watch()
        self.watch()
        self.assertEqual(self.needs(), {"abcd1234": "not started"})
        self.assertRegex(self.p("status"), r"not started\. No agent could get this work: \[from CoS\] Next The reason: .*command not found")
        self.assertEqual(sum(c[:2] == ["pane", "run"] for c in self.calls()), 1, "it is tried once")

    TRUST = "Adding a new directory:\n/data\n❯ No, exit\n  Yes, add it"

    def test_an_agent_that_does_not_start(self):
        self.live("", "idle", ("w1:p2", "claude", "idle"))
        self.screen(self.TRUST)
        self.started(0.5)
        self.watch()
        self.assertEqual(self.needs(), {}, "it has one minute")
        self.assertRegex(self.p("status"), r"w1:p2 \| Claude Code \| starts now\n")
        self.started(2)
        self.watch()
        self.assertEqual(self.needs(), {"w1:p2": "not started"})
        self.assertRegex(self.p("status"), r"w1:p2 \| Claude Code \| not started\n")
        self.screen("")
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        self.assertIn("Saved.", self.p("send", "demo", "one", "--message", "More"))
        self.watch()
        self.assertEqual([c for c in self.calls() if c[1] in ("prompt", "send-keys", "send-text")], [], "nothing answers the question or goes to the CoS")
        self.live("", "idle")
        (self.data / "watch/queue.json").write_text("[]")
        self.watch()
        self.assertEqual(self.needs(), {})
        self.assertEqual((self.data / "web/starts.json").read_text().strip(), "{}")

    def test_an_agent_that_started(self):
        self.started(2, pane="w1:p1")
        self.terminals(ago(1.5))
        self.assertEqual(self.needs(), {SID[:8]: "not started"}, "it has a session, but not its first message")
        self.talk(SID, (1, "user", "[from CoS] fix it"))
        self.assertEqual(self.needs(), {SID[:8]: "waits for your reply"})
        self.watch()
        self.assertEqual((self.data / "web/starts.json").read_text().strip(), "{}")

    def test_the_earlier_session_of_the_terminal(self):
        """The new agent asks about trust. An automatic replacement or new work would answer the question."""
        self.talk(SID, (400, "user", "[from CoS] Build it"), (300, "assistant", "BUILT"))
        self.context(SID, 90)
        self.started(2, pane="w1:p1")
        self.terminals(ago(100))
        self.watch()
        self.assertEqual(self.prompts("w1:p1"), [])
        self.assertEqual(self.needs(), {SID[:8]: "not started"})
        self.assertNotIn("/exit", str(self.calls()))

    def test_agents_without_a_first_message(self):
        self.started(5, message=False, pane="w1:p1")
        self.terminals(ago(4))
        self.assertEqual(self.needs(), {SID[:8]: "waits for your reply"}, "it has started")
        self.live("", "idle", ("w1:p2", "claude", "idle"))  # opened with `p task` or `claude` in a terminal, so there is no record
        self.assertEqual(self.needs(), {"w1:p2": "waits for your reply"})
        self.started(5, message=False)  # opened on the page, and it has no session
        self.assertEqual(self.needs(), {"w1:p2": "not started"})
        self.live("", "idle", ("w1:p2", "codex", "idle"))
        self.assertEqual(self.needs(), {"w1:p2": "waits for your reply"})

    def test_start_is_recorded(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        self.p("task", "demo", "one", "--tab", "Review it", "--no-code")
        self.assertTrue(json.loads((self.data / "web/starts.json").read_text())["w1:p2"]["message"])

    def terminals(self, linked):
        """The time when the hook linked the session of demo/one to its terminal"""
        (self.data / "web/terminals.json").write_text(json.dumps(
            {"w1:p1": {"claude": [SID, linked]}, "w1:p9": {"claude": [COS, ago(500)]}}))

    def test_only_one_cos(self):
        self.live(cos="")
        runs = self.home / "runs"
        (self.home / "fake/claude").write_text(f"#!/bin/sh\necho $$ >> '{runs}'\nexec sleep 60\n")

        def start(pane):
            return subprocess.Popen([sys.executable, str(REPO / "bin/p"), "cos"], env={**self.env, "HERDR_PANE_ID": pane}, cwd=self.home,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        both = {pane: start(pane) for pane in ("w1:p1", "w1:p2")}
        try:
            self.wait_for(lambda: runs.exists() and any(x.poll() is not None for x in both.values()))
            first = next(p for p, x in both.items() if x.poll() is None)
            second = next(p for p, x in both.items() if x.poll() is not None)
            self.assertEqual(len(runs.read_text().split()), 1)
            self.assertIn(f"runs in terminal {first}", both[second].stdout.read())
            self.env["HERDR_PANE_ID"] = second
            self.assertIn(f"Another CoS already runs in terminal {first}", self.hook("start", "task", cwd=self.cos, sid=SID2))
            self.env["HERDR_PANE_ID"] = first
            self.assertNotIn("Another CoS", self.hook("start", "task", cwd=self.cos, sid=COS))
            both[first].kill()  # a crash
            both[first].wait()
            again = both["again"] = start(second)
            self.wait_for(lambda: len(runs.read_text().split()) == 2)
            self.assertIsNone(again.poll())
        finally:
            for x in both.values():
                x.kill()
                x.wait()
                x.stdout.close()

    def test_a_cos_started_by_hand(self):
        self.live(one="")
        self.env["HERDR_PANE_ID"] = "w1:p2"
        self.assertIn("Another CoS already runs in terminal w1:p9", self.hook("start", "task", cwd=self.cos, sid=SID2))
        self.env["HERDR_PANE_ID"] = "w1:p9"
        self.assertNotIn("Another CoS", self.hook("start", "task", cwd=self.cos, sid=COS))
        del self.env["HERDR_PANE_ID"]
        self.assertIn("Another CoS already runs in terminal w1:p9", self.hook("start", "task", cwd=self.cos, sid=SID2))

    def test_no_restart_next_to_a_new_cos(self):
        self.watch()
        self.talk(SID2, (1, "user", "hello"), cwd=self.cos)
        self.cli("pending")
        self.link("w1:p1", SID, "w1:p2", SID2)
        self.agents(("w1:p1", "claude", "idle"), ("w1:p2", "claude", "idle"))
        self.watch()
        self.assertEqual([c for c in self.calls() if c[:2] == ["pane", "run"]], [])

    def test_a_crash_of_the_cos(self):
        self.watch()
        self.live(cos="")
        self.watch()
        runs = [c for c in self.calls() if c[:2] == ["pane", "run"]]
        self.assertEqual([r[2] for r in runs], ["w1:p9"])
        self.assertIn("p cos --agent claude --message-file", runs[0][3])

    def test_normal_end_of_the_cos(self):
        self.watch()
        self.run_script("hooks/task_hook.py", "record", "--tool", "claude",
                        stdin=json.dumps({"session_id": COS, "cwd": str(self.cos), "hook_event_name": "SessionEnd"}))
        self.live(cos="")
        self.watch()
        self.assertEqual([c for c in self.calls() if c[:2] == ["pane", "run"]], [])

    def test_send_and_the_limit_of_agents(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        (self.home / "local.toml").write_text("[limits]\nmax_agents = 1\n")
        self.env["AGENTIC_CONFIG"] = str(self.home / "local.toml")
        self.assertIn("Sent to 11111111", self.p("send", "demo", "one", "--message", "More"))
        self.assertEqual(self.prompts("w1:p1"), ["[from CoS] More" + COVERED])
        self.live(one="working")
        self.assertIn("Saved.", self.p("send", "demo", "one", "--message", "Second"))
        self.assertIn("this work waits", self.p("task", "demo", "two", "--goal", "G", "--tab", "Third"))
        self.assertRegex(self.p("status"), r"(?s)Work that waits.*demo/one, since .*Second.*demo/two, since .*Third")
        self.watch()
        self.assertEqual(len(self.prompts("w1:p1")), 1)
        self.live()
        self.watch()
        self.assertEqual(self.prompts("w1:p1")[1:], ["[from CoS] Second" + COVERED])
        self.watch()
        self.assertEqual([c for c in self.calls() if c[:2] == ["pane", "run"]], [], "the agent that just got work counts")
        self.state(started={})
        self.watch()
        self.assertIn("task demo two", next(c for c in self.calls() if c[:2] == ["pane", "run"])[3])
        self.assertNotIn("Work that waits", self.p("status"))

    def fresh(self, *lines):
        """The agent in w1:p1 has a new session with only these lines"""
        self.link("w1:p1", SID2, "w1:p9", COS)
        self.talk(SID2, *lines)

    def test_a_message_that_covers_no_answer(self):
        self.fresh((5, "user", "[from CoS] fix it"))  # stopped with Esc in its first turn
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        self.p("send", "demo", "one", "--message", "More")
        self.assertEqual(self.prompts("w1:p1"), ["[from CoS] More"])

    def test_text_of_the_user_has_no_reminder(self):
        self.p("send", "demo", "one", "--message", "More")
        self.assertEqual(self.prompts("w1:p1"), ["More"])

    def test_a_message_that_waited_is_checked_when_it_is_sent(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        self.fresh((5, "user", "[from CoS] fix it"))
        self.live(one="working")
        self.assertIn("Saved.", self.p("send", "demo", "one", "--message", "More"))
        self.assertNotIn("replied", (self.data / "watch/queue.json").read_text())
        self.talk(SID2, (1, "assistant", "Red or blue?"))
        self.live()
        self.watch()
        self.assertEqual(self.prompts("w1:p1"), ["[from CoS] More" + COVERED])
        self.assertEqual(self.prompts("w1:p9"), [])

    def test_a_message_that_waited_without_an_answer(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        self.fresh((5, "user", "[from CoS] fix it"))
        self.live(one="working")
        self.p("send", "demo", "one", "--message", "More")
        self.live()
        self.watch()
        self.assertEqual(self.prompts("w1:p1"), ["[from CoS] More"])

    def test_the_first_message_has_no_reminder(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        self.p("task", "demo", "two", "--goal", "G", "--tab", "Go")
        run = next(c for c in self.calls() if c[:2] == ["pane", "run"])[3]
        self.assertEqual(open(run.split()[-1]).read(), "[from CoS] Go")

    def test_a_talk_of_the_user_is_not_disturbed(self):
        self.talk(SID, (5, "user", "let us talk"), (4, "assistant", "yes"))
        self.env["CLAUDE_CODE_SESSION_ID"] = COS
        for args in (("send", "demo", "one", "--message", "x"), ("replace", "demo", "one"), ("end", "demo", "one")):
            self.assertIn("talks to this agent directly", self.p(*args, ok=False))
        self.assertIn("Sent", self.p("send", "demo", "one", "--message", "x", "--user-agreed"))
        self.context(SID, 85)
        self.watch()
        self.watch()
        self.assertEqual(sum("Ask the user in one sentence" in x for x in self.prompts("w1:p1")), 1)
        self.assertNotIn("/exit", self.prompts("w1:p1"))

    def test_replaces_a_full_session(self):
        self.answer()
        self.talk(SID, (100, "user", "[from CoS] fix it"), (99, "assistant", "half"))
        self.context(SID, 79)
        self.watch()
        self.assertNotIn("/exit", self.prompts("w1:p1"))
        self.context(SID, 81)
        self.watch()
        self.wait_for(lambda: any(c[:2] == ["pane", "run"] for c in self.calls()))
        self.assertIn("/exit", self.prompts("w1:p1"))
        run = next(c for c in self.calls() if c[:2] == ["pane", "run"])
        self.assertEqual(run[2], "w1:p1", "in the same terminal")
        self.assertIn("Continue this task", open(run[3].split()[-1]).read())

    def test_replaces_the_quiet_cos(self):
        self.answer()
        for used, minutes, replaced in ((39, 0, False), (45, 30, False), (45, 0, True)):
            if minutes:
                self.talk(COS, (minutes, "user", "news"), cwd=self.cos)
            else:
                f = self.home / f".claude/projects/x/{COS}.jsonl"
                f.write_text(f.read_text().splitlines()[0] + "\n")
            self.context(COS, used)
            self.watch()
            if replaced:
                self.wait_for(lambda: "/exit" in self.prompts("w1:p9"))
                self.wait_for(lambda: any(c[:2] == ["pane", "run"] for c in self.calls()))
            else:
                time.sleep(0.3)
                self.assertNotIn("/exit", self.prompts("w1:p9"), (used, minutes))

    def test_usage_limit(self):
        self.answer()
        limit = [100, time.time() + 3000]
        self.context(COS, 10, [limit])
        self.talk(SID, (100, "user", "[from CoS] fix it"), (99, "assistant", "You've hit your session limit · resets 3pm"))
        self.watch()
        self.wait_for(lambda: any(c[:2] == ["pane", "run"] for c in self.calls()))
        self.assertIn("task demo one --agent codex", next(c for c in self.calls() if c[:2] == ["pane", "run"])[3])
        self.assertEqual(self.prompts("w1:p9"), [])
        self.live(cos="")
        self.assertIn("&& codex", self.p("cos", "--no-open"))

    def test_an_agent_replaces_itself(self):
        self.answer()
        self.env.update(HERDR_PANE_ID="w1:p1", CLAUDE_CODE_SESSION_ID=SID)
        self.assertIn("after your reply", self.p("replace", "demo", "one", "--user-agreed"))
        self.wait_for(lambda: any(c[:2] == ["pane", "run"] for c in self.calls()))


del test_manage  # its tests run in their own file
