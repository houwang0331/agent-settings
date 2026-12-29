import json
import os
import re
import socket
import sys
import time
import unittest
from urllib.parse import quote

from test_server import LOGIN, PageBase
from test_tasks import REPO, SID

sys.path.insert(0, str(REPO / "lib"))
import pagelib  # noqa: E402

LONG = "# Result\n\n" + "\n".join(f"line {i}" for i in range(50))
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 300


def html(title="Backup plan", body="<p>We keep 14 copies.</p>", head=""):
    return f"<!doctype html>\n<html><head><title>{title}</title>{head}</head><body>{body}</body></html>\n"


class TestPages(PageBase):
    def setUp(self):
        super().setUp()
        self.folder = self.data / "pages"

    def add(self, text, *args, ok=True, cwd=None):
        """Run `page.py add`. Returns the name of the page, or the error."""
        f = self.home / "draft.html"
        f.write_text(text)
        out = self.run_script("bin/page.py", "add", str(f), *args, ok=ok, cwd=cwd)
        return re.search(r"^Saved: .*/(.+)$", out, re.M)[1] if ok else out

    def pages(self, search=""):
        return json.loads(self.http(f"/api/pages?q={quote(search)}")[1])["pages"]

    def titles(self, search=""):
        return [p["title"] for p in self.pages(search)]

    def post(self, name, what, body=None):
        status, answer, _ = self.http(f"/api/pages/{quote(name)}/{what}", body or {"x": 1})
        return status, json.loads(answer)

    def content(self, name):
        return json.loads(self.http(f"/api/pages/{quote(name)}")[1])["html"]

    def answer(self, text):
        """What the fake agent answers"""
        (self.home / "answer-claude").write_text(text)

    def test_add_and_list(self):
        self.make_task()
        name = self.add(html("Backup & plan: 计划"), cwd=self.task)
        self.assertRegex(name, r"^\d{8}-\d{6}-backup-plan-计划\.html$")
        page = self.pages()[0]
        self.assertEqual((page["name"], page["title"], page["place"], page["undo"]), (name, "Backup & plan: 计划", "demo / one", False))
        self.assertLess(abs(time.time() - pagelib.T.ts_key(page["at"])), 60)
        self.assertIn("We keep 14 copies.", self.content(name))
        self.assertNotEqual(self.add(html("Backup & plan: 计划")), name)  # the same title in the same second
        self.assertEqual(self.http("/api/pages/none.html")[0], 404)

    def test_order_is_the_creation_time(self):
        self.run_script("bin/page.py", "open")
        for name, title in (("20260101-100000-a.html", "A"), ("20260301-100000-c.html", "C"), ("20260201-100000-b.html", "B")):
            (self.folder / name).write_text(html(title))
        own = self.folder / "my own.html"  # a file that the user copied into the folder
        own.write_text(html("Own"))
        self.assertEqual(self.titles(), ["Own", "C", "B", "A"])
        at = self.pages()[0]["at"]
        os.utime(self.folder / "20260101-100000-a.html", (4e9, 4e9))
        time.sleep(1.1)
        self.answer("<<<<<<< OLD\n14 copies\n=======\n30 copies\n>>>>>>> NEW")
        self.assertTrue(self.post("my own.html", "ask", {"question": "Change it"})[1]["changed"])
        self.assertEqual(self.titles(), ["Own", "C", "B", "A"])
        if sys.platform == "darwin":  # Linux does not tell Python when a file was made
            self.assertEqual(self.pages()[0]["at"], at)

    def test_only_pages_of_the_folder(self):
        self.run_script("bin/page.py", "open")
        (self.folder / "index.json").write_text("[]")
        (self.folder / ".hidden.html").write_text(html())
        (self.folder / "folder.html").mkdir()
        (self.home / "secret.html").write_text(html("Secret"))
        (self.folder / "link.html").symlink_to(self.home / "secret.html")
        self.assertEqual(self.pages(), [])
        for name in ("index.json", ".hidden.html", "folder.html", "link.html", "../token", "..%2Ftoken", "..%2F..%2Fsecret.html", "a%00.html"):
            self.assertEqual(self.http(f"/api/pages/{name}")[0], 404, name)
            self.assertEqual(self.http(f"/api/pages/{name}/delete", {"x": 1})[0], 404, name)
        self.assertTrue((self.data / "token").exists())

    def test_search(self):
        self.add(html("Backup plan", "<style>p { color: green }</style><p>We keep 14 <b>Copies</b>.</p>"))
        self.add(html("Kaffee", "<p>Große Tassen &amp; Kannen</p>"))
        for search, found in (("", 2), ("backup", 1), ("COPIES 14", 1), ("plan kannen", 0), ("GROSSE &", 1), ("green", 0), ("html", 0)):
            self.assertEqual(len(self.titles(search)), found, search)

    def test_delete(self):
        name, other = self.add(html()), self.add(html("Other"))
        self.answer("<<<<<<< OLD\n14\n=======\n30\n>>>>>>> NEW")
        self.post(name, "ask", {"question": "Change it"})
        self.assertTrue((self.folder / ".before" / name).exists())
        self.assertEqual(self.post(name, "delete")[0], 200)
        self.assertEqual(self.titles(), ["Other"])
        self.assertFalse((self.folder / ".before" / name).exists())
        self.assertEqual(self.post(name, "delete")[0], 404)
        self.assertTrue((self.folder / other).exists())

    def test_refused_pages(self):
        web = "https://evil.example/x"
        for bad in (html(""), "<p>No head</p>", html(head="<script>1</script>"), html(head=f"<link rel=stylesheet href={web}>"),
                    html(head=f'<meta http-equiv="refresh" content="0;url={web}">'), html(head=f"<style>@import '{web}';</style>"),
                    html(head=f"<style>p {{ background: url( '{web}' ) }}</style>"), html(body=f'<p style="background:URL({web})">'),
                    html(body='<img src="data:x" onerror="x()">'), html(body="<svg OnLoad=x()></svg>"), html(body=f"<img src={web}>"),
                    html(body=f'<img src="data:," srcset="{web} 2x">'), html(body=f"<iframe src={web}></iframe>"), html(body="<form></form>"),
                    html(body='<a href="javascript:x()">x</a>'), html(body='<a href=" JavaScript:x()">x</a>'), html(body='<a href="/api/quit">x</a>'),
                    html(body=f'<svg><image href="{web}"/></svg>'), html(body=f'<svg><use xlink:href="{web}#a"/></svg>'), html(body='<img src="none.png">')):
            with self.subTest(bad=bad):
                self.assertIn("Not saved", self.add(bad, ok=False))
        self.assertEqual(list(self.folder.glob("*.html")), [])
        self.add(html(body=f'<a href="{web}">x</a><a href="#b">y</a><svg><title>t</title><use href="#c"/></svg><p id=b style="fill:url(#d)">&lt;script&gt;</p>'))

    def test_pictures_are_in_the_page(self):
        (self.home / "a b.png").write_bytes(PNG)
        name = self.add(html(body=f'<img alt="x" src="a%20b.png"><img src=\'{self.home}/a b.png\'>'))
        text = self.content(name)
        self.assertEqual(text.count("data:image/png;base64,"), 2)
        self.assertNotIn("a b.png", text)
        # the agent gets a short name in the place of the picture, and the picture stays when the page changes
        self.answer('<<<<<<< OLD\n<img alt="x" src="data:picture-1;">\n=======\n<img alt="y" src="data:picture-1;">\n>>>>>>> NEW')
        self.assertTrue(self.post(name, "ask", {"question": "Change it"})[1]["changed"])
        self.assertEqual(self.content(name), text.replace('alt="x"', 'alt="y"'))
        self.assertNotIn("base64", (self.home / "prompt-claude").read_text())
        self.answer('<<<<<<< OLD\nalt="y"\n=======\nalt="y"><img src="data:picture-2;"\n>>>>>>> NEW')
        self.assertIn("picture that does not exist", self.post(name, "ask", {"question": "Change it"})[1]["problem"])

    def test_question(self):
        name = self.add(html())
        self.answer("Because a mistake can be **old**.")
        before = {f: f.stat().st_mtime_ns for f in self.folder.rglob("*")}
        history = [{"question": "First?", "quote": "", "answer": "Yes."}]
        status, answer = self.post(name, "ask", {"question": "Why 14?", "quote": "We keep 14 copies.", "history": history})
        self.assertEqual((status, answer), (200, {"answer": "Because a mistake can be **old**.", "changed": False, "problem": ""}))
        prompt = (self.home / "prompt-claude").read_text()
        for part in (html().strip().splitlines()[0], "<selected>\nWe keep 14 copies.\n</selected>\nQuestion: Why 14?", "Question: First?\nYour answer: Yes."):
            self.assertIn(part, prompt)
        self.assertEqual({f: f.stat().st_mtime_ns for f in self.folder.rglob("*")}, before, "nothing is saved")
        for bad in ({"question": " "}, {"quote": "x"}, {"question": 1}, {"question": "x", "history": [{}]}, [1]):
            self.assertEqual(self.post(name, "ask", bad)[0], 400)

    def test_change_and_undo(self):
        name = self.add(html())
        old = self.content(name)
        self.answer("I changed it.\n\n<<<<<<< OLD\n<p>We keep 14 copies.</p>\n=======\n<p>We keep 30 copies.</p>\n<p>New.</p>\n>>>>>>> NEW\n")
        self.assertEqual(self.post(name, "ask", {"question": "Change it"})[1], {"answer": "I changed it.", "changed": True, "problem": ""})
        self.assertEqual(self.content(name), old.replace("14 copies.</p>", "30 copies.</p>\n<p>New.</p>"))
        self.assertTrue(self.pages()[0]["undo"])
        self.post(name, "undo")
        self.assertEqual((self.content(name), self.pages()[0]["undo"]), (old, False))
        self.post(name, "undo")
        self.assertEqual(self.content(name), old)
        self.add(html("Second"), "--replace", name)
        self.assertEqual(self.titles(), ["Second"])
        self.post(name, "undo")
        self.assertEqual(self.content(name), old)

    def test_a_wrong_change_changes_nothing(self):
        name = self.add(html(body="<p>one two two</p>"))
        old = self.content(name)
        for before, after, problem in (("three", "x", "does not occur"), ("two", "x", "occurs 2 times"), ("", "x", "does not occur"),
                                       ("one", "<script>x</script>", "<script> is not allowed"), ("<title>Backup plan</title>", "", "no <title>")):
            self.answer(f"Done.\n<<<<<<< OLD\n{before}\n=======\n{after}\n>>>>>>> NEW")
            answer = self.post(name, "ask", {"question": "Change it"})[1]
            self.assertFalse(answer["changed"])
            self.assertIn(problem, answer["problem"])
            self.assertEqual(self.content(name), old)
        self.answer("<<<<<<< OLD\none\n>>>>>>> NEW")  # a wrong form counts as no answer
        status, answer = self.post(name, "ask", {"question": "Change it"})
        self.assertEqual(status, 409)
        self.assertIn("wrong form", answer["error"])
        self.assertFalse(self.pages()[0]["undo"])

    def test_no_change_after_the_user_left(self):
        name = self.add(html())
        self.answer("<<<<<<< OLD\n14\n=======\n30\n>>>>>>> NEW")
        fake = self.home / "fake/claude"
        fake.write_text(fake.read_text().replace("#!/bin/sh\n", "#!/bin/sh\nsleep 1\n") + f"touch '{self.home}/finished'\n")
        body = b'{"question": "Change it"}'
        port, key = json.loads((self.data / "server.json").read_text())["port"], (self.data / "token").read_text()
        with socket.create_connection(("127.0.0.1", port)) as s:
            s.sendall(f"POST /api/pages/{name}/ask HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Card-Token: {key}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            time.sleep(0.3)
        end = time.time() + 10
        while not (self.home / "finished").exists() and time.time() < end:
            time.sleep(0.05)
        self.assertTrue((self.home / "finished").exists())
        time.sleep(0.3)
        self.assertEqual((self.content(name).count("14 copies"), self.pages()[0]["undo"]), (1, False))

    def test_pages_are_protected(self):
        (self.home / "config.local.toml").write_text(f'tailscale_login = "{LOGIN}"')
        self.env["AGENTIC_CONFIG"] = str(self.home / "config.local.toml")
        name = self.add(html())
        (self.data / "hosts").write_text("my-computer\n")
        phone = {"Host": "my-computer", "Tailscale-User-Login": LOGIN, "X-Page": "1"}
        path = f"/api/pages/{name}"
        for url, body in ((path, None), ("/api/pages", None), *((f"{path}/{what}", {"question": "x"}) for what in ("ask", "undo", "delete"))):
            for headers in ({}, {**phone, "Tailscale-User-Login": "other"}, {**phone, "X-Page": "0"}, {**phone, "Origin": "https://evil.example"}, {**phone, "Origin": "null"}):
                self.assertEqual(self.http(url, body, token=False, **headers)[0], 403, (url, headers))
        self.assertEqual(self.http(path, token=False, **phone)[0], 200)
        # no address gives the HTML itself, and only this tab allows styles in the HTML
        for url in (f"/pages/{name}", "/pages", "/files", "/p-0123456789ab"):
            status, answer, headers = self.http(url, token=False)
            self.assertEqual((status, b"14 copies" in answer), (200, False))
            self.assertIn("script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data:; connect-src 'self'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe", self.http("/")[2]["Content-Security-Policy"])
        page = self.http("/pages", token=False)[1].decode()
        self.assertRegex(page, r'<section id="chat"[^>]* hidden>')  # the chat is closed until the user opens it
        script = self.http("/pages.js", token=False)[1].decode()
        self.assertIn('"allow-same-origin allow-popups allow-popups-to-escape-sandbox"', script)
        self.assertNotIn("allow-scripts\"", script)

    def stop(self, reply):
        """Run the Stop hook. Returns the line that the user sees."""
        out = self.run_script("hooks/page_hook.py", "--tool", "claude", stdin=json.dumps(
            {"session_id": SID, "cwd": str(self.home), "last_assistant_message": reply}))
        self.assertFalse((self.home / "data/agentic-code/hook-errors.log").exists())
        return json.loads(out)["systemMessage"] if out else ""

    def test_long_reply(self):
        self.assertEqual(self.stop("Short answer.\n1. Yes\n2. No"), "")
        self.assertTrue((self.data / "server.json").exists())  # the page is ready after every turn
        self.assertRegex(self.stop(LONG), rf"^This reply: http://127.0.0.1:\d+/\?{SID}$")
        self.assertTrue(self.stop("Code:\n```py\n" + "x = 1\n" * 10 + "```"))
        self.assertTrue(self.stop("长" * 100 * 21))  # Chinese text is two columns wide
        self.assertEqual(self.pages(), [])

    def test_template_is_a_valid_page(self):
        text = (REPO / "skills/page/template.html").read_text()
        self.assertEqual(pagelib.check(text).title, "TITLE OF THE PAGE")

    def test_bad_input_does_not_break_the_session(self):
        self.assertEqual(self.run_script("hooks/page_hook.py", "--tool", "claude", stdin="not json"), "")
        self.assertIn("page", (self.home / "data/agentic-code/hook-errors.log").read_text())


if __name__ == "__main__":
    unittest.main()
