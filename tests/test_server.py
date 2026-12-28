import json
import os
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from test_tasks import REPO, SID, Base

LOGIN = "you@example.com"


class PageBase(Base):
    def setUp(self):
        super().setUp()
        self.env.update(PAGE_PORT="0", PAGE_NO_OPEN="1")
        self.data = self.home / "data/agentic-code/web"

    def tearDown(self):
        self.run_script("bin/page.py", "stop")
        super().tearDown()

    def http(self, path, body=None, token=True, **headers):
        port = json.loads((self.data / "server.json").read_text())["port"]
        if token:
            headers["X-Card-Token"] = (self.data / "token").read_text()
        body = body if isinstance(body, bytes) else body and json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", body, headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read(), e.headers


class TestServer(PageBase):
    def start(self, config=""):
        """Start the server with this text as config.local.toml. Returns its port."""
        f = self.home / "config.local.toml"
        f.write_text(config)
        self.env["AGENTIC_CONFIG"] = str(f)
        self.run_script("bin/page.py", "open")
        (self.data / "hosts").write_text("my-computer\nmy-computer.example.ts.net\n")
        return json.loads((self.data / "server.json").read_text())["port"]

    def device(self, path="/api/ping", body=None, **headers):
        """The status of a request as `tailscale serve` sends it here, from the page on the user's phone. None removes a header."""
        headers = {"Host": "my-computer", "Tailscale-User-Login": LOGIN, "X-Page": "1", **{k.replace("_", "-"): v for k, v in headers.items()}}
        return self.http(path, body, token=False, **{k: v for k, v in headers.items() if v is not None})[0]

    def test_page_is_protected(self):
        port, api = self.start(), "/api/ping"
        self.assertEqual(self.http("/", token=False)[0], 200)
        self.assertEqual(self.http(api)[0], 200)
        self.assertEqual(self.http(api, Host=f"localhost:{port}")[0], 200)
        self.assertEqual(self.http(api, token=False)[0], 403)
        self.assertEqual(self.http(api, Host="evil.example")[0], 403)
        self.assertEqual(self.http("/vendor/../token")[0], 404)
        self.assertEqual(self.http("/api/quit", {"x": 1}, token=False)[0], 403)
        rules = self.http("/")[2]["Content-Security-Policy"]
        self.assertIn("default-src 'none'; script-src 'self'; style-src 'self';", rules)
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)

    def test_other_devices_are_refused_by_default(self):
        for config in ("", 'tailscale_login = ""', "tailscale_login = true", "a mistake"):
            with self.subTest(config=config):
                port = self.start()
                (self.home / "config.local.toml").write_text(config)
                for path in ("/", "/api/ping"):
                    self.assertEqual(self.device(path), 403)
                    self.assertEqual(self.device(path, Tailscale_User_Login=""), 403)
                    status, answer, _ = self.http(path, Host=f"my-computer:{port}")  # also with the key
                    self.assertEqual(status, 403)
                    self.assertNotIn(b"ailscale", answer)
                self.assertEqual(self.http("/api/ping", token=False, **{"Tailscale-User-Login": LOGIN, "X-Page": "1"})[0], 403)
        for name in ("/", "/app.js", "/common.js"):
            self.assertNotRegex(self.http(name)[1].decode().lower(), "tailscale|connect a phone|qrcode")

    def test_login_of_tailscale(self):
        port = self.start(f'tailscale_login = "{LOGIN}"')
        for path in ("/", "/app.js", "/api/ping", "/api/pages"):
            self.assertEqual(self.device(path), 200)
            self.assertEqual(self.device(path, Host="my-computer.example.ts.net"), 200)
            self.assertEqual(self.device(path, Tailscale_User_Login="other-login"), 403)
            self.assertEqual(self.device(path, Tailscale_User_Login=None), 403)
            self.assertEqual(self.device(path, Tailscale_User_Login=""), 403)
            self.assertEqual(self.device(path, Host="evil.example"), 403)
        self.assertEqual(self.device(Tailscale_User_Login=LOGIN.upper()), 200)
        self.assertEqual(self.http("/api/ping", Host="my-computer")[0], 403)  # the key does not replace the login
        self.assertEqual(self.http("/api/ping", Host=f"127.0.0.1:{port}")[0], 200)  # this computer still uses the key
        self.assertEqual(self.device(Host=f"127.0.0.1:{port}"), 403)  # and the login does not replace the key there

    def test_requests_of_other_websites(self):
        self.start(f'tailscale_login = "{LOGIN}"')
        end, body = f"/api/sessions/{SID}/end", {"x": 1}  # 409: the request is allowed, but there is no such session
        self.assertEqual(self.device(end, body, Origin="http://my-computer"), 409)
        self.assertEqual(self.device(end, body, Origin="https://my-computer.example.ts.net", Host="my-computer.example.ts.net"), 409)
        for path in (end, f"/api/sessions/{SID}/replace"):
            self.assertEqual(self.http(path, body)[0], 409)
            self.assertEqual(self.http(path, body, token=False)[0], 403)
            self.assertEqual(self.device(path, body, Tailscale_User_Login="other-login"), 403)
            self.assertEqual(self.device(path, body, Tailscale_User_Login=None), 403)
            self.assertEqual(self.device(path, body, Origin="https://evil.example"), 403)
            self.assertEqual(self.device(path, body, X_Page=None), 403)
        for origin in ("https://evil.example", "http://my-computer:3000", "http://my-computer.evil.example", "null", ""):
            with self.subTest(origin=origin):
                self.assertEqual(self.device(end, body, Origin=origin), 403)
                self.assertEqual(self.device(Origin=origin), 403)
        for path, data in ((end, body), ("/api/quit", {"x": 1}), ("/api/ping", None)):
            self.assertEqual(self.device(path, data, X_Page=None), 403)  # a form or a picture of another website
        port = json.loads((self.data / "server.json").read_text())["port"]
        ask = urllib.request.Request(f"http://127.0.0.1:{port}{end}", method="OPTIONS", headers={
            "Host": "my-computer", "Tailscale-User-Login": LOGIN, "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-page"})
        with self.assertRaises(urllib.error.HTTPError) as answer:  # a browser asks this before it sends X-Page
            urllib.request.urlopen(ask, timeout=30)
        with answer.exception as e:
            self.assertFalse([h for h in e.headers if h.lower().startswith("access-control-")])

    def test_images(self):
        self.start(f'tailscale_login = "{LOGIN}"')
        folder, png, jpg = self.home / "data/agentic-code/web/images", b"\x89PNG\r\n\x1a\n1", b"\xff\xd8\xff2"
        for data, kind, end in ((png, "image/png", ".png"), (jpg, "image/jpeg", ".jpg")):
            status, answer, _ = self.http("/api/images", data)
            saved = json.loads(answer)
            self.assertEqual((status, Path(saved["path"]).read_bytes(), Path(saved["path"]).parent), (200, data, folder))
            self.assertTrue(saved["name"].endswith(end))
            status, answer, headers = self.http(f"/api/images/{saved['name']}")
            self.assertEqual((status, answer, headers["Content-Type"]), (200, data, kind))
        self.assertEqual((folder.stat().st_mode & 0o777, Path(saved["path"]).stat().st_mode & 0o777), (0o700, 0o600))
        for bad in (b"<svg onload=alert(1)>", b"GIF89a", b"text"):
            self.assertEqual(self.http("/api/images", bad)[0], 400)
        self.assertEqual(self.http("/api/images", png, **{"Content-Length": "15000001"})[0], 400)
        self.assertEqual(len(list(folder.iterdir())), 2)
        (folder / "notes.png").write_bytes(png)
        self.assertTrue((folder / "../token").is_file(), "the key is one folder above the images")
        for name in ("notes.png", "../token", "..%2Ftoken", "20260101-000000-abcdef.png"):
            self.assertEqual(self.http(f"/api/images/{name}")[0], 404)
        # the same checks as for all other requests
        shown = f"/api/images/{saved['name']}"
        for path, body in (("/api/images", png), (shown, None)):
            self.assertEqual(self.http(path, body, token=False)[0], 403)
            self.assertEqual(self.device(path, body), 200)
            self.assertEqual(self.device(path, body, Tailscale_User_Login="other-login"), 403)
            self.assertEqual(self.device(path, body, X_Page=None), 403)
            self.assertEqual(self.device(path, body, Origin="https://evil.example"), 403)

    def test_images_are_deleted_after_a_day(self):
        self.start()
        folder, png = self.home / "data/agentic-code/web/images", b"\x89PNG\r\n\x1a\n1"
        names = [json.loads(self.http("/api/images", png)[1])["name"] for _ in range(3)]
        (folder / "notes.png").write_bytes(png)
        for name, hours in ((names[0], 25), (names[1], 23), ("notes.png", 99)):
            os.utime(folder / name, (time.time() - hours * 3600,) * 2)
        new = json.loads(self.http("/api/images", png)[1])["name"]
        self.assertEqual({f.name for f in folder.iterdir()}, {names[1], names[2], new, "notes.png"}, "a file of the user stays")
        os.utime(folder / names[2], (time.time() - 25 * 3600,) * 2)
        self.run_script("bin/page.py", "stop")
        self.run_script("bin/page.py", "open")
        end = time.time() + 5
        while (folder / names[2]).exists() and time.time() < end:
            time.sleep(0.05)
        self.assertEqual({f.name for f in folder.iterdir()}, {names[1], new, "notes.png"})

    def test_open_and_stop(self):
        first = self.run_script("bin/page.py", "open")
        self.assertEqual(self.run_script("bin/page.py", "open"), first)
        self.assertIn("Stopped", self.run_script("bin/page.py", "stop"))
        self.assertIn("not running", self.run_script("bin/page.py", "stop"))

    def test_start_needs_no_name_lookup(self):
        """The lookup can take 35 seconds, and page.py waits only 8 seconds for the server."""
        code = ("import socket, sys\n"
                "def lookup(*args): raise SystemExit('name lookup')\n"
                "socket.getfqdn = socket.gethostbyaddr = lookup\n"
                f"sys.path.insert(0, {str(REPO / 'web')!r})\n"
                "import server\n"
                "s = server.bind()\n"
                "print(s.server_name, s.server_port == s.server_address[1] > 0)\n")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env, cwd=self.home)
        self.assertEqual(r.stdout.strip(), "127.0.0.1 True", r.stderr)


if __name__ == "__main__":
    unittest.main()
