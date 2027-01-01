import json

from test_server import PageBase
from test_tasks import REPO, SID, SID2

FAKE = """#!/usr/bin/env python3
import json, os, pathlib, sys
a, here = sys.argv[1:], pathlib.Path(__file__).parent
def log():
    with (here / "log").open("a") as f:
        f.write(json.dumps(a) + "\\n")
def fail(code):
    print(json.dumps({"error": {"code": code, "message": code}}))
    sys.exit(1)
if a[:2] == ["agent", "list"]:
    print(json.dumps({"result": {"agents": json.loads((here / "agents").read_text())}}))
elif a[:2] == ["workspace", "list"]:
    print(json.dumps({"result": {"workspaces": [{"label": "other", "workspace_id": "w1"}]}}))
elif a[1] == "create":
    log()
    print(json.dumps({"result": {"root_pane": {"pane_id": "w1:p2"}}}))
elif a[:2] == ["pane", "run"]:
    log()
elif a[:2] == ["agent", "get"] and (here / "broken").exists():
    fail("agent_not_found")
elif a[:2] == ["pane", "read"]:
    print("p: command not found")
elif a[1] == "process-info":
    print(json.dumps({"result": {"process_info": {"foreground_process_group_id": os.getppid()}}}))
elif a[2] not in ("w1:p1", "w1:p2"):
    fail("agent_not_found")
elif a[1] == "read":
    print((here / "screen").read_text()) if a[3:5] == ["--source", "visible"] else fail("agent_not_idle")
elif a[1] == "prompt" and a[2] == "w1:p2":
    fail("agent_blocked")
elif a[1] != "get":
    log()
"""
ASK = "● Bash\n Do you want to proceed?\n ❯ 1. Yes\n   2. No"


class SessionsBase(PageBase):
    def setUp(self):
        super().setUp()
        self.fake = self.home / "herdr"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o755)
        self.env.update(HERDR_BIN_PATH=str(self.fake), HERDR_START_SECONDS="0.5")
        self.agents(("w1:p1", "claude", "idle"))
        self.screen("top" + "\n" * 20 + "end   \n\n")
        self.make_task()
        self.run_script("bin/page.py", "open")

    def agents(self, *rows):
        (self.home / "agents").write_text(json.dumps(
            [{"pane_id": p, "agent": a, "agent_status": s, "terminal_title_stripped": f"T {p}", "cwd": str(self.task)} for p, a, s in rows]))

    def screen(self, text):
        (self.home / "screen").write_text(text)

    def watch(self, **q):
        return json.loads(self.http("/api/watch?" + "&".join(f"{k}={v}" for k, v in q.items()))[1])

    def sessions(self):
        return {s["id"]: s for s in self.watch()["list"]["sessions"]}

    def post(self, pane, what, **body):
        code, text, _ = self.http(f"/api/terminals/{pane}/{what}", body)
        return code, json.loads(text)

    def sent(self):
        log = self.home / "log"
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

    def turn(self, sid, lines, pane="w1:p1", event="Stop", **env):
        """What the hooks of an agent do when a turn ends."""
        self.session(sid, lines)
        old, self.env = self.env, {**self.env, "HERDR_PANE_ID": pane, **env}
        payload = json.dumps({"session_id": sid, "cwd": str(self.task), "hook_event_name": event, "last_assistant_message": "",
                              "transcript_path": str(self.home / ".claude/projects/x" / f"{sid}.jsonl")})
        self.run_script("session-history/save_sessions.py", "hook", "--tool", "claude", stdin=payload)
        self.run_script("hooks/page_hook.py", "--tool", "claude", stdin=payload)
        self.env = old
        self.assertFalse((self.home / "data/agentic-code/hook-errors.log").exists())


class TestSessions(SessionsBase):
    def test_list_and_chat(self):
        self.assertEqual([(s["session"], s["title"], s["project"], s["task"]) for s in self.sessions().values()], [("", "T w1:p1", "demo", "one")])
        self.turn(SID, [(0, "user", "First <b>"), (1, "assistant", "Checking."), (2, "assistant", "Done."), (3, "user", "<task-notification>x"),
                        (4, "assistant", "Also this."), (5, "user", "<command-name>/config</command-name><command-args></command-args>")])
        self.turn(SID2, [(0, "user", "Nested")], CLAUDE_CODE_SESSION_ATTENDED="0")  # an agent's own session does not take the terminal
        s = self.sessions()
        self.assertEqual((s[SID]["pane"], s[SID]["title"], s[SID]["needs"], s[SID]["managed"]), ("w1:p1", "T w1:p1", "waits for your reply", True))
        self.assertEqual((s[SID2]["pane"], s[SID2]["status"]), ("", "ended"))
        chat = self.watch(chat=SID)["chat"]["messages"]
        self.assertEqual([(m["role"], m["text"]) for m in chat],
                         [("user", "First <b>"), ("agent", "Done."), ("agent", "Also this."), ("user", "/config")])
        self.assertEqual(chat[1]["earlier"], ["Checking."])

    def test_message_on_another_device(self):
        """A device that did not send the message sees it once: before the agent has it in its log, after that, and when the turn is saved."""
        self.turn(SID, [(0, "user", "Hi"), (1, "assistant", "1. Yes\n2. Chat about it")])
        self.agents(("w1:p1", "claude", "working"))
        log = self.home / ".claude/projects/x" / f"{SID}.jsonl"

        def write(**record):
            with open(log, "a") as f:
                f.write(json.dumps({"uuid": record["timestamp"], "cwd": str(self.task), **record}) + "\n")

        def shown():
            return [m["text"] for m in self.watch(chat=SID)["chat"]["messages"] if m["role"] == "user"]
        answer = "1. Yes\n\nMy comments on your response:\n\n1. About this text:\n> Yes\nwhy?\n\nImage: /a/images/20261231-100000-abcdef.png"
        at = self.post("w1:p1", "message", text=answer, session=SID)[1]["at"]
        self.assertEqual(shown(), ["Hi", answer])
        write(type="user", timestamp=at, message={"content": answer})
        self.assertEqual(shown(), ["Hi", answer])
        at = self.post("w1:p1", "message", text="Wait", session=SID)[1]["at"]  # the agent works, so it reads this message later
        self.assertEqual(shown(), ["Hi", answer, "Wait"])
        write(type="attachment", timestamp=at, attachment={"type": "queued_command", "commandMode": "prompt", "prompt": "Wait", "origin": {"kind": "human"}})
        self.assertEqual(shown(), ["Hi", answer, "Wait"])
        self.turn(SID, [])
        self.assertEqual(shown(), ["Hi", answer, "Wait"])
        log.unlink()  # the saved history alone also has all messages
        self.assertEqual(shown(), ["Hi", answer, "Wait"])

    def test_pasted_text(self):
        self.turn(SID, [(0, "user", '\n<pasted_content id="a8a5">\nMy comments:\n\n> a\nb\n</pasted_content id="a8a5">\n'), (1, "assistant", "OK")])
        self.assertEqual(self.watch(chat=SID)["chat"]["messages"][0]["text"], "My comments:\n\n> a\nb")

    def test_order(self):
        """The newest start is first, and later messages do not change the order."""
        self.agents(("w1:p1", "claude", "idle"), ("w1:p3", "pi", "idle"))
        self.turn(SID, [(20, "user", "Started second")])
        self.turn(SID2, [(10, "user", "Started first")], pane="")
        order = [s["id"] for s in self.watch()["list"]["sessions"]]
        self.assertEqual(order, ["w1:p3", SID, SID2])  # the program in w1:p3 started now
        self.turn(SID2, [(50, "user", "Again")], pane="")
        self.assertEqual([s["id"] for s in self.watch()["list"]["sessions"]], order)
        self.assertEqual(len({self.watch()["list"]["version"] for _ in range(12)}), 1)

    def test_needs_you(self):
        self.turn(SID, [(0, "user", "[from CoS] Fix it"), (1, "assistant", "Done")])
        self.assertEqual([m.get("by") for m in self.watch(chat=SID)["chat"]["messages"]], ["COS", None])
        for status, word in (("idle", "waits for your reply"), ("working", ""), ("blocked", "waits for you"), ("done", "waits for your reply")):
            self.agents(("w1:p1", "claude", status))
            self.assertEqual(self.sessions()[SID]["needs"], word)
        self.agents()
        self.assertEqual((self.sessions()[SID]["status"], self.sessions()[SID]["needs"], self.sessions()[SID]["managed"]), ("ended", "", False))

    def test_start_the_cos(self):
        self.agents()
        self.http("/api/sessions", {"project": "cos", "task": "cos", "agent": "claude"})
        self.assertTrue((self.home / "projects/cos/TASK.md").is_file())
        self.assertIn("p cos --agent claude", (self.home / "log").read_text())
        self.assertIn(["cos", "cos"], self.watch()["list"]["tasks"])

    def test_without_herdr(self):
        self.turn(SID, [(0, "user", "Hi"), (1, "assistant", "Hello")])
        self.fake.unlink()
        d = self.watch()["list"]
        self.assertIn("not installed", d["problem"])
        self.assertEqual([s["id"] for s in d["sessions"]], [SID])

    def test_screen_and_input(self):
        self.assertEqual(self.watch(pane="w1:p1")["screen"]["screen"], "top\n\n\nend")
        self.assertIn("not_found", self.watch(pane="w1:p9")["screen"]["problem"])
        text = "--two\nlines \"$HOME\" 中文"
        self.assertEqual(self.post("w1:p1", "message", text=text)[0], 200)
        self.assertEqual(self.post("w1:p1", "type", text="a\nb")[0], 200)
        self.assertEqual(self.sent(), [["agent", "prompt", "w1:p1", text], ["pane", "send-text", "w1:p1", "a b"]])
        code, body = self.post("w1:p2", "message", text="hi")
        self.assertEqual(code, 409)
        self.assertIn("waits at a question", body["error"])

    def test_start(self):
        self.assertEqual([a["name"] for a in json.loads(self.http("/api/agents")[1])["agents"]], ["claude", "codex"])
        body = {"project": "demo", "task": "one", "agent": "codex"}
        code, text, _ = self.http("/api/sessions", body)
        self.assertEqual((code, json.loads(text)["pane"]), (200, "w1:p2"))
        command = f"{REPO}/bin/p task demo one --agent codex"
        tab, run = self.sent()
        self.assertEqual(tab, ["tab", "create", "--workspace", "w1", "--label", "one", "--cwd", str(self.task), "--no-focus"])
        self.assertEqual(run, ["pane", "run", "w1:p2", command])
        self.agents()  # no session of the project runs, and no workspace has its name
        self.http("/api/sessions", body)
        self.assertEqual(self.sent()[2][:4], ["workspace", "create", "--label", "demo"])
        for bad in ({"task": "two"}, {"project": "../x"}, {"agent": "sh"}, {"agent": 1}):
            self.assertIn(self.http("/api/sessions", {**body, **bad})[0], (400, 409))
        self.assertEqual(len(self.sent()), 4)
        self.assertEqual(self.http("/api/sessions", body, token=False)[0], 403)
        (self.home / "broken").touch()
        code, text, _ = self.http("/api/sessions", body)
        self.assertEqual((code, b"command not found" in text), (409, True))

    def test_unfinished_text(self):
        self.screen("❯ old message\n\x1b[0m❯\xa0\x1b[0m\x1b[2mTry \"fix it\"\x1b[0m\n status")
        self.assertEqual(self.post("w1:p1", "message", text="one")[1]["unfinished"], "")
        self.screen("❯ old message\n\x1b[38;2;136;136;136m❯\xa0\x1b[0mhalf a sentence\n status")
        self.assertEqual(self.post("w1:p1", "message", text="two")[1]["unfinished"], "half a sentence")
        self.assertEqual(self.post("w1:p1", "message", text="three", force=True)[1]["unfinished"], "")
        self.assertEqual([x[3] for x in self.sent()], ["one", "three"])

    def test_old_screen(self):
        self.screen(ASK.replace("●", " "))
        self.assertEqual(self.post("w1:p1", "keys", keys=["1"], screen=ASK)[0], 200)  # only a blinking mark differs
        self.screen(ASK.replace("Bash", "rm -rf"))
        code, body = self.post("w1:p1", "keys", keys=["1"], screen=ASK)
        self.assertEqual((code, "screen changed" in body["error"]), (409, True))
        self.assertEqual(self.post("w1:p1", "keys", keys=["esc"], screen=ASK)[0], 200)
        self.assertEqual([x[3:] for x in self.sent()], [["1"], ["esc"]])

    def test_refused(self):
        for pane, what, data in [("w1:p9", "type", {"text": "x"}), ("--help", "message", {"text": "x"}), ("w1:p1", "keys", {"keys": ["ctrl+z"]}),
                                 ("w1:p1", "keys", {"keys": "1"}), ("w1:p1", "message", {"text": " "})]:
            self.assertIn(self.post(pane, what, **data)[0], (400, 409))
        self.assertEqual(self.http("/api/watch", token=False)[0], 403)
        self.assertEqual(self.http("/api/terminals/w1:p1/keys", {"keys": ["1"]}, token=False)[0], 403)
        self.assertEqual(self.sent(), [])
