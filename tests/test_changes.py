import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode

from test_server import LOGIN
from test_sessions import SessionsBase
from test_tasks import SID


class ChangesBase(SessionsBase):
    """A task with one worktree. The branch starts at the commit "one" of origin/main."""

    def setUp(self):
        super().setUp()
        self.origin, self.tree = self.home / "origin.git", self.home / "wt/app/demo-one"
        self.git("init", "-q", "--bare", "-b", "main", str(self.origin), cwd=self.home)
        self.git("clone", "-q", str(self.origin), str(self.tree), cwd=self.home)
        self.git("checkout", "-q", "-b", "main")
        self.write("app.py", "".join(f"line {i}\n" for i in range(1, 101)))
        self.write("gone.txt", "bye\n")
        self.write("old name.txt", "".join(f"text {i}\n" for i in range(20)))
        self.commit("one")
        self.git("push", "-q", "-u", "origin", "main")
        self.git("checkout", "-q", "-b", "work")
        (self.task / "worktrees.txt").write_text(f"{self.tree}\n")

    def git(self, *args, cwd=None):
        r = subprocess.run(["git", *args], cwd=cwd or self.tree, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def write(self, name, text):
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)


class TestChanges(ChangesBase):
    KEY = "demo/one/0/all"

    def changes(self, key=KEY, **q):
        time.sleep(1)  # the server looks at most once per second
        return self.watch(diff=key, **q)["diff"]

    def files(self, key=KEY):
        return {f["file"]: f for f in self.changes(key)["files"]}

    def ask(self, what, key=KEY, **q):
        code, text, _ = self.http(f"/api/diff/{what}?{urlencode({'diff': key, **q})}")
        return code, json.loads(text)

    def lines(self, file, key=KEY):
        code, answer = self.ask("file", key, file=file)
        self.assertEqual(code, 200, answer)
        return [line for h in answer["hunks"] for line in h["lines"]]

    def change_app(self):
        self.write("app.py", "".join(f"line {i}\n" if i != 50 else "<b>changed</b>\nadded\n" for i in range(1, 101)))

    def test_kinds_of_files(self):
        self.change_app()
        self.commit("two")
        (self.tree / "gone.txt").unlink()
        self.git("mv", "old name.txt", "new name.txt")
        self.write("a folder/ä file.txt", "one\ntwo")
        self.write("picture.png", b"\x89PNG\0\1")
        self.write("empty", "")
        found = self.files()
        self.assertEqual({n: (f["kind"], f["add"], f["del"], f["binary"]) for n, f in found.items()}, {
            "app.py": ("changed", 2, 1, False), "gone.txt": ("deleted", 0, 1, False), "new name.txt": ("renamed", 0, 0, False),
            "a folder/ä file.txt": ("new", 2, 0, False), "picture.png": ("new", 0, 0, True), "empty": ("new", 0, 0, False)})
        self.assertEqual(found["new name.txt"]["old"], "old name.txt")
        self.assertEqual(self.lines("a folder/ä file.txt"), ["+one", "+two", "\\ No newline at end of file"])
        self.assertEqual(self.lines("gone.txt"), ["-bye"])
        for name in ("new name.txt", "picture.png", "empty"):
            self.assertEqual(self.lines(name), [])
        self.assertNotIn("app.py", self.files("demo/one/0/uncommitted"), "it is committed")
        self.git("add", "-A")  # Git tracks the new files now
        self.assertEqual({n: (f["kind"], f["binary"]) for n, f in self.files().items()}, {n: (f["kind"], f["binary"]) for n, f in found.items()})

    def test_lines_of_a_file(self):
        self.change_app()
        code, answer = self.ask("file", file="app.py")
        hunk, = answer["hunks"]
        self.assertEqual((code, hunk["old"], hunk["new"], answer["total"]), (200, 47, 47, 100))
        self.assertEqual(hunk["lines"][2:7], [" line 49", "-line 50", "+<b>changed</b>", "+added", " line 51"], "HTML is only text in the data")
        code, more = self.ask("lines", file="app.py", first=1, last=3)
        self.assertEqual((code, more), (200, {"hash": answer["hash"], "lines": ["line 1", "line 2", "line 3"]}))
        self.assertEqual(self.ask("lines", file="app.py", first=99, last=500)[1]["lines"], ["line 99", "line 100"])
        self.assertEqual(self.ask("lines", file="app.py", first="x", last=3)[0], 400)
        self.assertEqual(self.ask("lines", file="app.py", first=1)[0], 400)

    def test_top_of_the_view(self):
        """The base is the common commit, also when main has newer commits, and the server does not fetch."""
        base = self.git("rev-parse", "--short", "HEAD")
        self.change_app()
        self.commit("two")
        self.git("checkout", "-q", "main")
        self.write("other.txt", "from main\n")
        self.commit("three")
        self.git("push", "-q")
        self.git("checkout", "-q", "work")
        d = self.changes()
        self.assertEqual((d["what"], d["has_all"], d["branch"], d["base"]["commit"], d["base"]["name"]), ("all", True, "work", base, "origin/main"))
        self.assertEqual([f["file"] for f in d["files"]], ["app.py"])
        d = self.changes("demo/one/0/uncommitted")
        self.assertEqual((d["what"], d["base"]["commit"], d["files"]), ("uncommitted", self.git("rev-parse", "--short", "HEAD"), []))

    def test_no_changes_after_a_merge(self):
        self.change_app()
        self.commit("two")
        self.git("push", "-q", "origin", "work:main")
        self.git("fetch", "-q")
        self.assertEqual(self.changes()["files"], [])

    def test_repository_without_origin(self):
        self.git("remote", "remove", "origin")
        self.write("new.txt", "x\n")
        d = self.changes()
        self.assertEqual((d["what"], d["has_all"], d["base"]["name"], [f["file"] for f in d["files"]]), ("uncommitted", False, "", ["new.txt"]))

    def test_repository_without_commit(self):
        tree = self.home / "wt/fresh/demo-one"
        self.git("init", "-q", str(tree), cwd=self.home)
        (tree / "a.txt").write_text("x\n")
        self.git("add", "a.txt", cwd=tree)
        (tree / "b.txt").write_text("y\n")
        (self.task / "worktrees.txt").write_text(f"{tree}\n")
        d = self.changes()
        self.assertEqual((d["base"], [(f["file"], f["kind"], f["add"]) for f in d["files"]]), (None, [("a.txt", "new", 1), ("b.txt", "new", 1)]))

    def test_links_are_not_followed(self):
        secret = self.home / "secret"
        secret.mkdir()
        (secret / "key").write_text("very secret\n")
        (self.tree / "link").symlink_to(secret / "key")
        (self.tree / "folder").symlink_to(secret)
        (self.tree / "app.py").unlink()
        (self.tree / "app.py").symlink_to(secret / "key")
        found = self.files()
        self.assertEqual({n: f["note"] for n, f in found.items()}, {"link": "Link", "folder": "Link", "app.py": "Link"})
        self.assertEqual(self.lines("link")[0], f"+{secret / 'key'}", "only the target, as in Git")
        self.assertNotIn("very secret", json.dumps([self.lines(n) for n in found]))
        self.assertEqual(self.ask("file", file="folder/key")[0], 404)
        # a folder that becomes a link after Git listed its files
        self.write("real/key", "mine\n")
        self.assertIn("real/key", self.files())
        (self.tree / "real/key").unlink()
        (self.tree / "real").rmdir()
        (self.tree / "real").symlink_to(secret)
        self.assertNotIn(b"very secret", self.http(f"/api/diff/file?{urlencode({'diff': self.KEY, 'file': 'real/key'})}")[1])

    def test_only_files_in_the_list(self):
        self.change_app()
        (self.home / "outside.txt").write_text("outside\n")
        for name in ("gone.txt", "../../../outside.txt", str(self.home / "outside.txt"), "", ".git/config", "app.py/"):
            with self.subTest(name):
                self.assertEqual(self.ask("file", file=name), (404, {"error": "This file has no changes."}))
                self.assertEqual(self.ask("lines", file=name, first=1, last=9)[0], 404)
        for key in ("demo/one/1/all", "demo/two/0/all", "demo/one/0/main", "demo/one/-1/all", "../one/0/all", str(self.tree), ""):
            with self.subTest(key):
                self.assertEqual(self.ask("file", key, file="app.py")[0], 404)
        self.assertEqual(self.changes("demo/one/7/all")["problem"], "This worktree does not exist any more.")
        self.assertEqual(self.http("/api/diff/file")[0], 400)

    def test_access(self):
        self.change_app()
        for path in (f"/api/diff/file?diff={self.KEY}&file=app.py", f"/api/diff/lines?diff={self.KEY}&file=app.py&first=1&last=2", f"/api/watch?diff={self.KEY}"):
            self.assertEqual(self.http(path)[0], 200)
            self.assertEqual(self.http(path, token=False)[0], 403)
            self.assertEqual(self.http(path, Host="evil.example")[0], 403)
            self.assertEqual(self.http(path, token=False, Host="my-computer", **{"Tailscale-User-Login": LOGIN, "X-Page": "1"})[0], 403)

    def test_worktrees_of_the_task(self):
        trees = lambda: next(iter(self.sessions().values()))["trees"]  # noqa: E731
        self.assertEqual(trees(), [[0, "app"]])
        for name in ("wt/app/second", "wt/lib/demo-one"):
            self.git("clone", "-q", str(self.origin), str(self.home / name), cwd=self.home)
        (self.task / "worktrees.txt").write_text(f"{self.tree}\n/not/there\nrelative\n{self.home}/wt/app/second\n{self.home}/wt/lib/demo-one\n")
        self.assertEqual(trees(), [[0, "app/demo-one"], [3, "app/second"], [4, "lib"]], "the number is the line in worktrees.txt")
        (self.task / "worktrees.txt").write_text("")
        self.assertEqual(trees(), [])

    def test_only_changed_files_get_a_new_hash(self):
        self.change_app()
        self.write("new.txt", "x\n")
        before = self.changes()
        self.write("new.txt", "y\n")
        after = self.changes(diff_v=before["version"])
        old, new = ({f["file"]: f["hash"] for f in d["files"]} for d in (before, after))
        self.assertEqual((old["app.py"] == new["app.py"], old["new.txt"] == new["new.txt"]), (True, False))
        self.assertEqual(self.ask("file", file="new.txt")[1]["hash"], new["new.txt"])

    def test_git_starts_no_program_of_the_repository(self):
        """Settings of the repository cannot change the format or start a program, and the index of the agent stays as it is."""
        ran = self.home / "ran"
        program = self.home / "program"
        program.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
        program.chmod(0o755)
        for name, value in (("diff.external", program), ("diff.x.command", program), ("diff.x.textconv", program), ("core.fsmonitor", program),
                            ("color.ui", "always"), ("diff.noprefix", "true"), ("diff.suppressBlankEmpty", "true"), ("diff.context", "0"),
                            ("status.showUntrackedFiles", "no")):
            self.git("config", name, str(value))
        (self.tree / ".git/info/attributes").write_text("*.py diff=x\n")
        self.change_app()
        self.write("new.txt", "\nx\n")
        time.sleep(1.1)  # until the time in the index is older than the next one
        os.utime(self.tree / "gone.txt")  # this file has no changes, but Git would write its new time into the index
        index = (self.tree / ".git/index").read_bytes()
        self.assertEqual(set(self.files()), {"app.py", "new.txt"})
        self.assertEqual(self.lines("app.py")[2:5], [" line 49", "-line 50", "+<b>changed</b>"])
        self.assertEqual((ran.exists(), (self.tree / ".git/index").read_bytes() == index), (False, True))

    def test_names_that_look_like_a_diff(self):
        for name in ("@@ -1 +1 @@", "diff --git a b", "a\nb", 'quote".txt', "-- x", "tab\t\\ä\x01"):
            self.write(name, "text\n")
        self.commit("two")
        self.write("app.py", "diff --git a/x b/x\n@@ -1 +1 @@\n-- x\n++ y\n")
        found = self.files()
        self.assertEqual(set(found), {"@@ -1 +1 @@", "diff --git a b", "a\nb", 'quote".txt', "-- x", "tab\t\\ä\x01", "app.py"})
        self.assertEqual((found["app.py"]["add"], found["app.py"]["del"]), (4, 100))
        self.assertEqual(self.lines("app.py")[-4:], ["+diff --git a/x b/x", "+@@ -1 +1 @@", "+-- x", "+++ y"])
        for name in ("a\nb", "tab\t\\ä\x01", 'quote".txt'):
            self.assertEqual(self.lines(name), ["+text"])

    def test_session_that_ended(self):
        self.turn(SID, [(0, "user", "Hi"), (1, "assistant", "Done.")])
        self.agents()
        s = self.sessions()[SID]
        self.assertEqual((s["pane"], s["trees"]), ("", [[0, "app"]]), "it can still be read")
