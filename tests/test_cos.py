import json
import os
import time
from datetime import datetime, timezone

import test_manage
from test_tasks import SID, SID2

COS = "99999999-2222-3333-4444-555555555555"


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
        self.state(since=ago(600))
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

    def test_reports_only_work_of_the_cos(self):
        self.talk(SID, (200, "user", "a question of the user"), (199, "assistant", "ANSWER"))
        self.watch()
        self.assertEqual(self.prompts("w1:p9"), [])
        self.talk(SID, (100, "user", "[from CoS] fix it"), (99, "assistant", "FIXED"))
        self.screen("❯ half a message")  # the user types in the terminal of the CoS
        self.watch()
        self.assertEqual(self.prompts("w1:p9"), [])
        self.screen("")
        self.live(cos="working")
        self.watch()
        self.assertEqual(self.prompts("w1:p9"), [])
        self.live()
        self.watch()
        self.watch()
        self.assertEqual(len(self.prompts("w1:p9")), 1, "each report is sent once")
        self.assertRegex(self.prompts("w1:p9")[0], r"(?s)^\[from script\].*`demo/one` \(11111111\) is finished:\nFIXED")

    def test_reports_a_question_and_a_crash(self):
        self.talk(SID, (10, "user", "[from CoS] fix it"))
        self.screen("Allow this command?")
        self.live(one="blocked")
        self.watch()
        self.screen("")
        self.watch()
        self.assertIn("waits for an answer", self.prompts("w1:p9")[0])
        self.assertIn("Allow this command?", self.prompts("w1:p9")[0])
        self.live(one="")
        self.watch()
        self.assertIn("stopped without a normal end", self.prompts("w1:p9")[-1])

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
        self.assertEqual(self.prompts("w1:p1"), ["[from CoS] More"])
        self.live(one="working")
        self.assertIn("Saved.", self.p("send", "demo", "one", "--message", "Second"))
        self.assertIn("this work waits", self.p("task", "demo", "two", "--goal", "G", "--tab", "Third"))
        self.assertRegex(self.p("status"), r"(?s)Work that waits.*demo/one, since .*Second.*demo/two, since .*Third")
        self.watch()
        self.assertEqual(len(self.prompts("w1:p1")), 1)
        self.live()
        self.watch()
        self.assertEqual(self.prompts("w1:p1")[1:], ["[from CoS] Second"])
        self.watch()
        self.assertEqual([c for c in self.calls() if c[:2] == ["pane", "run"]], [], "the agent that just got work counts")
        self.state(started={})
        self.watch()
        self.assertIn("task demo two", next(c for c in self.calls() if c[:2] == ["pane", "run"])[3])
        self.assertNotIn("Work that waits", self.p("status"))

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
        self.assertIn("The work continues in Codex", self.prompts("w1:p9")[0])
        self.assertNotIn("is finished", self.prompts("w1:p9")[0])
        self.live(cos="")
        self.assertIn("&& codex", self.p("cos", "--no-open"))

    def test_an_agent_replaces_itself(self):
        self.answer()
        self.env.update(HERDR_PANE_ID="w1:p1", CLAUDE_CODE_SESSION_ID=SID)
        self.assertIn("after your reply", self.p("replace", "demo", "one", "--user-agreed"))
        self.wait_for(lambda: any(c[:2] == ["pane", "run"] for c in self.calls()))


del test_manage  # its tests run in their own file
