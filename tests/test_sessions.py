import json

from test_cards import CardBase

FAKE = """#!/usr/bin/env python3
import json, pathlib, sys
a, log = sys.argv[1:], pathlib.Path(__file__).with_name("log")
def fail(code):
    print(json.dumps({"error": {"code": code, "message": code}}))
    sys.exit(1)
if a[:2] == ["agent", "list"]:
    print(json.dumps({"result": {"agents": [{"pane_id": "w1:p1", "agent": "pi", "agent_status": "idle", "cwd": "/tmp/x"}]}}))
elif a[2] not in ("w1:p1", "w1:p2"):
    fail("agent_not_found")
elif a[1] == "read":
    print("top" + "\\n" * 20 + "end   \\n\\n") if a[-2:] == ["--source", "visible"] else fail("agent_not_idle")
elif a[1] == "prompt" and a[2] == "w1:p2":
    fail("agent_blocked")
elif a[1] != "get":
    with log.open("a") as f:
        f.write(json.dumps(a) + "\\n")
"""


class TestSessions(CardBase):
    def setUp(self):
        super().setUp()
        self.fake = self.home / "herdr"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o755)
        self.env["HERDR_BIN_PATH"] = str(self.fake)
        self.card("open")

    def post(self, target, what, **body):
        return self.http(f"/api/sessions/{target}/{what}", body)

    def sent(self):
        return [json.loads(x) for x in (self.home / "log").read_text().splitlines()]

    def test_list_and_screen(self):
        s = json.loads(self.http("/api/sessions")[1])["sessions"][0]
        self.assertEqual((s["id"], s["agent"], s["status"], s["place"]), ("w1:p1", "pi", "idle", "x"))
        self.assertEqual(json.loads(self.http("/api/sessions/w1:p1/screen")[1])["screen"], "top\n\n\nend")
        self.assertEqual(self.http("/api/sessions", token=False)[0], 403)

    def test_input(self):
        text = "--two\nlines \"$HOME\" 中文"
        self.assertEqual(self.post("w1:p1", "message", text=text)[0], 200)
        self.assertEqual(self.post("w1:p1", "type", text="a\nb")[0], 200)
        self.assertEqual(self.post("w1:p1", "keys", keys=["down", "enter"])[0], 200)
        self.assertEqual(self.sent(), [["agent", "prompt", "w1:p1", text], ["pane", "send-text", "w1:p1", "a b"],
                                       ["agent", "send-keys", "w1:p1", "down", "enter"]])

    def test_refused(self):
        code, body, _ = self.post("w1:p2", "message", text="hi")
        self.assertEqual(code, 409)
        self.assertIn("waits at a question", json.loads(body)["error"])
        for target, what, data in [("w1:p9", "type", {"text": "x"}), ("--help", "message", {"text": "x"}), ("w1:p1", "keys", {"keys": ["ctrl+z"]}),
                                   ("w1:p1", "keys", {"keys": "1"}), ("w1:p1", "message", {"text": " "})]:
            self.assertIn(self.post(target, what, **data)[0], (400, 409))
        self.assertEqual(self.http("/api/sessions/w1:p1/keys", {"keys": ["1"]}, token=False)[0], 403)
        self.assertFalse((self.home / "log").exists())
