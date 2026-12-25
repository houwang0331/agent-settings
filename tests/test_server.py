import json
import unittest
import urllib.error
import urllib.request

from test_tasks import Base


class PageBase(Base):
    def setUp(self):
        super().setUp()
        self.env.update(CARD_PORT="0", CARD_NO_OPEN="1")
        self.cards = self.home / "data/agentic-code/cards"

    def tearDown(self):
        self.run_script("bin/card.py", "stop")
        super().tearDown()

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


class TestServer(PageBase):
    def test_page_is_protected(self):
        self.run_script("bin/card.py", "open")
        port = json.loads((self.cards / "server.json").read_text())["port"]
        api, phone = "/api/hosts", f"phone.example:{port}"
        self.assertEqual(self.http("/", token=False)[0], 200)
        self.assertEqual(self.http(api)[0], 200)
        self.assertEqual(self.http(api, token=False)[0], 403)
        self.assertEqual(self.http(api, Host="evil.example")[0], 403)
        self.assertEqual(self.http(api, Host=phone)[0], 403)
        (self.cards / "hosts").write_text("phone.example\n")
        self.assertEqual(self.http(api, Host=phone)[0], 200)
        self.assertEqual(self.http(api, token=False, Host=phone)[0], 403)
        self.assertEqual(self.http(api, Host="evil.example")[0], 403)
        self.assertEqual(self.http("/vendor/../token")[0], 404)
        self.assertEqual(self.http("/api/quit", {"x": 1}, token=False)[0], 403)
        rules = self.http("/")[2]["Content-Security-Policy"]
        self.assertIn("default-src 'none'; script-src 'self'; style-src 'self';", rules)
        self.assertEqual(self.cards.stat().st_mode & 0o777, 0o700)

    def test_open_and_stop(self):
        first = self.run_script("bin/card.py", "open")
        self.assertEqual(self.run_script("bin/card.py", "open"), first)
        self.assertIn("Stopped", self.run_script("bin/card.py", "stop"))
        self.assertIn("not running", self.run_script("bin/card.py", "stop"))


if __name__ == "__main__":
    unittest.main()
