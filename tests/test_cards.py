import json
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request

from test_tasks import REPO, SID, Base

ASK = {"title": "Which format?", "body": "Old decks use A.", "actions": [
    {"id": "a", "label": "Keep A", "default": True}, {"id": "b", "label": "Move to B", "detail": "Breaks old decks"}]}


class CardBase(Base):
    def setUp(self):
        super().setUp()
        self.env.update(CARD_PORT="0", CARD_NO_OPEN="1")
        self.cards = self.home / "data/agentic-code/cards"

    def tearDown(self):
        self.run_script("bin/card.py", "stop")
        super().tearDown()

    def card(self, *args, data=None, **k):
        return self.run_script("bin/card.py", *args, stdin=json.dumps(data) if data else "", **k)

    def start(self, *args, data=None):
        """Run card.py in the background, and return the process and the card's ID."""
        p = subprocess.Popen([sys.executable, str(REPO / "bin/card.py"), *args], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, env=self.env, cwd=self.home)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        p.stdin.write(json.dumps(data))
        p.stdin.close()
        return p, p.stdout.readline().split()[1]

    def http(self, path, body=None, token=True, **headers):
        port = json.loads((self.cards / "server.json").read_text())["port"]
        if token:
            headers["X-Card-Token"] = (self.cards / "token").read_text()
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", body and json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read(), e.headers

    def shown(self):
        return json.loads(self.http("/api/cards")[1])["cards"]


class TestCards(CardBase):
    def test_ask_and_answer(self):
        p, cid = self.start("ask", data=ASK)
        time.sleep(0.6)
        card = self.shown()[0]
        self.assertEqual((card["id"], card["waiting"]), (cid, True))
        self.assertEqual(self.http(f"/api/cards/{cid}/answer", {"choice": "zzz"})[0], 409)
        self.assertEqual(self.http(f"/api/cards/{cid}/answer", {"choice": "b", "words": "两行\n文字"})[0], 200)
        self.assertEqual(self.http(f"/api/cards/{cid}/answer", {"choice": "a"})[0], 409)
        line = p.stdout.read().strip()
        self.assertEqual(p.wait(5), 0)
        self.assertTrue(line.startswith(f"CARD ANSWER {cid}: "), line)
        self.assertEqual(json.loads(line.split(": ", 1)[1]),
                         {"question": "Which format?", "choice": "b", "label": "Move to B", "words": "两行\n文字"})
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.card("wait", cid).strip(), line)  # the answer can be read again

    def test_wait_again_close_and_order(self):
        self.assertIn("NO ANSWER YET", self.card("ask", "--wait", "0.3", data=ASK))
        self.card("ask", "--wait", "0.3", data={**ASK, "title": "Second"})
        self.assertEqual([c["title"] for c in self.shown()], ["Which format?", "Second"])
        cid = self.shown()[0]["id"]
        self.assertFalse(self.shown()[0]["waiting"])
        self.assertIn("Closed", self.card("close", cid, "answered in chat"))
        self.assertIn("CARD CLOSED", self.card("wait", cid))
        self.assertEqual(self.http(f"/api/cards/{cid}/answer", {"choice": "a"})[0], 409)

    def test_refuses_bad_cards(self):
        one = {**ASK, "actions": ASK["actions"][:1]}
        none = {**ASK, "actions": [{**a, "default": False} for a in ASK["actions"]]}
        chat = {**ASK, "actions": [ASK["actions"][0], {"id": "chat", "label": "Talk"}]}
        for bad, want in [(one, "2 or 3 actions"), (none, "exactly one"), (chat, "not 'chat'"), ({**ASK, "x": 1}, "unknown field"),
                          ({**ASK, "images": [{"path": "a.png"}]}, "absolute path"), ({**ASK, "title": " "}, "required")]:
            self.assertIn(want, self.card("ask", data=bad, ok=False))
        self.assertFalse((self.cards / "open").exists())

    def test_page_is_protected(self):
        self.card("ask", "--wait", "0.3", data={**ASK, "html": "<b>hi</b>"})
        self.assertEqual(self.http("/")[0], 200)
        self.assertEqual(self.http("/api/cards", token=False)[0], 403)
        self.assertEqual(self.http("/api/cards", Host="evil.example")[0], 403)
        port = json.loads((self.cards / "server.json").read_text())["port"]
        self.assertEqual(self.http("/api/cards", Host=f"phone.example:{port}")[0], 403)
        (self.cards / "hosts").write_text("phone.example\n")
        self.assertEqual(self.http("/api/cards", Host=f"phone.example:{port}")[0], 200)
        self.assertEqual(self.http("/api/cards", token=False, Host=f"phone.example:{port}")[0], 403)
        self.assertEqual(self.http("/api/cards", Host="evil.example")[0], 403)
        self.assertEqual(self.http("/file/../token")[0], 403)
        frame = self.shown()[0]["frame"]
        self.assertEqual(self.http(frame.split("?")[0], token=False)[0], 403)
        status, body, headers = self.http(frame, token=False)
        self.assertEqual(status, 200)
        self.assertIn(b"<b>hi</b>", body)
        self.assertTrue(headers["Content-Security-Policy"].startswith("sandbox allow-scripts; default-src 'none'"))
        self.assertEqual(self.cards.stat().st_mode & 0o777, 0o700)

    def test_picture_is_a_copy(self):
        pic = self.home / "a.png"
        pic.write_bytes(b"first")
        self.card("ask", "--wait", "0.3", data={**ASK, "images": [{"path": str(pic), "caption": "Before"}]})
        pic.write_bytes(b"later")
        self.assertEqual(self.http(self.shown()[0]["images"][0]["src"], token=False)[1], b"first")

    def test_answer_reaches_task_update(self):
        self.make_task()
        d = self.home / ".claude" / "projects" / "x"
        d.mkdir(parents=True)
        out = 'CARD c-0123abcd is on http://x\nCARD ANSWER c-0123abcd: {"question": "Format?", "label": "Keep A"}'
        (d / f"{SID}.jsonl").write_text(json.dumps({
            "type": "user", "uuid": "u1", "cwd": str(self.task), "timestamp": "2026-12-01T10:00:00Z",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": out}]}}) + "\n")
        text = self.cli("pending")
        self.assertIn('USER: CARD ANSWER c-0123abcd: {"question": "Format?"', text)
        self.assertNotIn("http://x", text)
        self.assertIn("may be out of date", self.hook("start", "task", sid="other"))


if __name__ == "__main__":
    unittest.main()
