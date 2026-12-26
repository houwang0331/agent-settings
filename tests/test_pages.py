import json
import os
import unittest
from urllib.parse import quote

from test_server import PageBase
from test_tasks import SID

LONG = "# Result\n\n" + "\n".join(f"line {i}" for i in range(50))


class TestPages(PageBase):
    def pages(self):
        return json.loads(self.http("/api/pages")[1])["pages"]

    def stop(self, reply, log=None, tool="claude"):
        """Run the Stop hook. Returns the line that the user sees."""
        f = self.home / "log.jsonl"
        f.write_text("".join(json.dumps({"timestamp": "2026-12-01T10:00:00Z", "cwd": str(self.home), **r}) + "\n" for r in log or []))
        out = self.run_script("hooks/page_hook.py", "--tool", tool, stdin=json.dumps(
            {"session_id": SID, "cwd": str(self.home), "transcript_path": str(f), "last_assistant_message": reply}))
        self.assertFalse((self.home / "data/agentic-code/hook-errors.log").exists())
        return json.loads(out)["systemMessage"] if out else ""

    def wrote(self, path, result="File created successfully at: x"):
        return [{"type": "user", "uuid": "1", "message": {"content": "Write <b>a report</b>"}},
                {"type": "assistant", "uuid": "2", "message": {"content": [
                    {"type": "tool_use", "id": "t", "name": "Write", "input": {"file_path": str(path), "content": "x"}}]}},
                {"type": "user", "uuid": "3", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": result}]}}]

    def test_long_reply(self):
        self.assertEqual(self.stop("Short answer.\n1. Yes\n2. No"), "")
        self.assertTrue((self.data / "server.json").exists())  # the page is ready after every turn
        self.assertRegex(self.stop(LONG), rf"This reply: http://127.0.0.1:\d+/\?{SID}$")
        self.assertTrue(self.stop("Code:\n```py\n" + "x = 1\n" * 10 + "```"))
        self.assertTrue(self.stop("长" * 100 * 21))  # Chinese text is two columns wide
        self.assertEqual(self.pages(), [])

    def test_new_files(self):
        report, old, hidden = self.home / "my report.md", self.home / "docs/old.md", self.home / ".claude/note.md"
        for f in (report, old, hidden):
            f.parent.mkdir(exist_ok=True)
            f.write_text("# First")
        self.assertEqual(self.stop("Done.", self.wrote(hidden)), "")
        self.assertEqual(self.stop("Done.", self.wrote(old, "The file has been updated")), "")
        self.assertIn("my report.md: http", self.stop("Done.", self.wrote(report)))
        self.assertEqual(self.stop("Done.", self.wrote(report)), "")
        self.assertIn("old.md: http", self.stop("I changed `docs/old.md`.", self.wrote(old, "The file has been updated")))
        page = self.pages()[0]
        self.http(f"/api/pages/{page['id']}/seen/{page['stamp']}", {"x": 1})
        old.write_text("# Second")
        self.assertTrue(self.pages()[0]["unread"])
        self.assertEqual(json.loads(self.http(f"/api/pages/{page['id']}")[1])["text"], "# Second")
        old.unlink()
        self.assertEqual(self.http(f"/api/pages/{page['id']}")[0], 404)

    def test_task_files(self):
        self.make_task()
        tree, report = self.home / "wt/code", self.task / "outputs/deep/report.md"
        for f in (tree / "DESIGN.md", report, self.task / "outputs/.hidden/x.md", self.task / "outputs/data.json", self.home / "loose.md"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("# Text")
        (self.task / "worktrees.txt").write_text(f"{tree}\n")
        self.stop("Done.", self.wrote(tree / "DESIGN.md"))
        self.stop("Done.", self.wrote(self.home / "loose.md"))
        os.utime(report, (4e9, 4e9))
        d = json.loads(self.http("/api/pages")[1])
        files = {p["title"]: (p["project"], p["task"], p["folder"], p["first"], p["unread"]) for p in d["pages"]}
        self.assertEqual(files, {"report.md": ("demo", "one", "outputs/deep", 0, False), "TASK.md": ("demo", "one", "", 2, False),
                                 "RULES.md": ("demo", "one", "", 1, False), "DESIGN.md": ("demo", "one", "~/wt/code", 0, True),
                                 "loose.md": ("", "", "~", 0, True)})
        self.assertEqual((d["pages"][0]["title"], d["tasks"]), ("report.md", [["demo", ""], ["demo", "one"]]))
        self.assertEqual(json.loads(self.http(f"/api/pages/{d['pages'][0]['id']}")[1])["text"], "# Text")
        self.stop("Changed.", self.wrote(report))  # the file is listed once when an agent also writes it
        self.assertEqual(len(self.pages()), 5)

    def test_pictures(self):
        self.make_task()
        out = self.task / "outputs"
        for name in ("a b.png", "deep/c.svg", "note.txt"):
            (out / name).parent.mkdir(exist_ok=True)
            (out / name).write_bytes(name.encode())
        (out / "link.png").symlink_to(out / "note.txt")  # another type of file under the name of a picture
        (out / "report.md").write_text("![x](a%20b.png)")
        self.run_script("bin/page.py", "open")
        ids = {p["title"]: (p["id"], p["picture"]) for p in self.pages()}
        self.assertEqual({k: v[1] for k, v in ids.items()}, {"TASK.md": False, "RULES.md": False, "report.md": False, "a b.png": True, "c.svg": True})
        get = lambda title, src="": self.http(f"/api/pages/{ids[title][0]}/picture?src={quote(src)}")
        self.assertEqual(get("a b.png")[:2], (200, b"a b.png"))
        self.assertEqual(json.loads(self.http(f"/api/pages/{ids['a b.png'][0]}")[1])["text"], "")
        for src in ("a%20b.png", "./a b.png", "deep/../a b.png", str(out / "a b.png")):
            self.assertEqual(get("report.md", src)[1], b"a b.png")
        self.assertEqual(get("report.md", "deep/c.svg")[2]["Content-Type"], "image/svg+xml")
        for src in ("", "none.png", "note.txt", "link.png", "../TASK.md", "a\0.png"):
            self.assertEqual(get("report.md", src)[0], 404)
        self.assertEqual(self.http(f"/api/pages/{ids['a b.png'][0]}/picture", token=False)[0], 403)
        self.assertIn("a b.png: http", self.run_script("bin/page.py", "show", str(out / "a b.png")))
        self.run_script("bin/page.py", "show", str(out / "note.txt"), ok=False)

    def test_codex_patch(self):
        (self.home / "plan.md").write_text("x")
        patch = "*** Begin Patch\n*** Add File: plan.md\n+x\n*** End Patch"
        log = [{"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": "go"}}},
               {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "1", "input": patch}}]
        self.assertIn("plan.md: http", self.stop("Done.", log, "codex"))

    def test_show_and_limit(self):
        f = self.home / "a.md"
        f.write_text("text")
        self.assertIn("a.md: http", self.run_script("bin/page.py", "show", str(f)))
        self.run_script("bin/page.py", "show", str(self.home / "none.md"), ok=False)
        index = self.data / "pages/index.json"
        first = json.loads(index.read_text())[0]
        index.write_text(json.dumps([{**first, "id": f"p-{i:012x}"} for i in range(100)]))
        self.stop(LONG)
        self.assertEqual(len(self.pages()), 100)

    def test_bad_input_does_not_break_the_session(self):
        self.assertEqual(self.run_script("hooks/page_hook.py", "--tool", "claude", stdin="not json"), "")
        self.assertIn("page", (self.home / "data/agentic-code/hook-errors.log").read_text())


if __name__ == "__main__":
    unittest.main()
