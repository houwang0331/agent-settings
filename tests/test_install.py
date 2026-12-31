"""The installer, settings.py and the check before a push, in a temporary home with a real copy of the repository."""
import json
import os
import shutil
import subprocess
import tomllib
import unittest

from test_tasks import REPO, Base

KEY = "sk-" + "ant-" + "a1b2c3d4e5" * 3  # in parts, so that this file itself can be pushed
PASSWORD = "pass" + "word: \"hunter2(abc)\""
MAIL, WORD = "me@" + "corp.test", "Secret" + "corp"


class InstallBase(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "repos/agent-settings"
        files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=REPO, capture_output=True,
                               text=True, check=True).stdout.split("\0")
        for f in filter(None, files):
            if (REPO / f).is_file():
                (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / f, self.repo / f)
        tools = self.home / ".local/bin"
        tools.mkdir(parents=True)
        for name in ("claude", "codex"):
            (tools / name).write_text("#!/bin/sh\n")
            (tools / name).chmod(0o755)
        self.env.update(PATH=f"{tools}:{os.environ['PATH']}", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL="/dev/null")
        self.settings = self.home / ".claude/settings.json"
        self.shared = self.repo / "claude/settings.json"
        self.local = self.repo / "config.local.toml"
        self.local.write_text(f'private_words = ["{WORD}"]\n')
        self.git("init", "-q", "-b", "main")
        self.commit("first")

    def sh(self, *args, ok=True):
        r = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def git(self, *args, ok=True):
        return self.sh("git", *args, ok=ok)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def install(self, *args, ok=True):
        return self.sh("bash", "install.sh", *args, ok=ok)

    def tool(self, *args, ok=True):
        return self.sh("python3", "bin/settings.py", *args, ok=ok)

    def change(self, path, **values):
        data = json.loads(path.read_text())
        data.update(values)
        path.write_text(json.dumps(data))


class TestInstall(InstallBase):
    def test_new_machine(self):
        self.assertIn("PROBLEM", self.install("--check", ok=False))
        self.assertFalse(self.settings.exists())
        self.install()
        self.assertFalse(self.settings.is_symlink())
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.settings.read_text()), json.loads(self.shared.read_text()))
        self.assertTrue((self.home / ".claude/skills/page/SKILL.md").exists())
        self.assertIn("0 problem(s)", self.install("--check"))
        self.assertNotIn("written", self.install())

    def test_update_from_link(self):
        self.settings.parent.mkdir()
        self.settings.symlink_to(self.shared)
        skills = self.home / ".claude/skills"
        skills.mkdir()
        (skills / "card").symlink_to(self.repo / "skills/card")  # a skill with another name now
        (skills / "mine").symlink_to(self.home / "nothing")  # not from this repository
        self.install()
        self.assertFalse(self.settings.is_symlink())
        self.assertFalse(list(self.settings.parent.glob("*.bak-*")))
        self.assertFalse((skills / "card").is_symlink())
        self.assertTrue((skills / "mine").is_symlink())
        self.change(self.settings, model="other")
        self.assertEqual(self.git("status", "--porcelain"), "")  # the repository no longer changes

    def test_codex_config(self):
        config = self.home / ".codex/config.toml"
        config.parent.mkdir()
        own = '# mine\nmodel = "x"\n\n[tui]  # look\n{}theme = "dark"\n\n[mcp_servers.other]\ncommand = "o"'
        provider = 'status_line_provider = { server = "codex-statusline", tool = "statusline" }\n'
        for choice in ("", 'status_line = ["model"]\n'):  # with its own status line, the user keeps it
            config.write_text(own.format(choice))
            config.chmod(0o600)
            self.install("--check", ok=False)
            self.assertEqual(config.read_text(), own.format(choice))
            self.install()
            text = config.read_text()
            self.assertEqual(text.partition("\n\n[mcp_servers.codex-statusline]")[0], own.format(choice or provider))
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(tomllib.loads(text)["mcp_servers"]["codex-statusline"]["args"][-1],
                             str(self.repo / "codex/statusline.py"))
            self.install()
            self.assertEqual(config.read_text(), text)
        for text in ("model = ", 'tui.theme = "dark"\n'):  # not valid, and a form in which [tui] cannot be added
            config.write_text(text)
            self.assertIn("Add this by hand", self.install(ok=False))
            self.assertEqual(config.read_text(), text)

    def skill(self, path, name="page"):
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(f"---\nname: {name}\ndescription: mine\n---\n")

    def tree(self):
        """Every path in the home with its link target or content, without .git and the cache of Python."""
        return {str(p): os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
                for p in self.home.rglob("*") if not {".git", "__pycache__"} & set(p.parts)}

    def test_existing_skills(self):
        for agent in (".agents", ".claude"):
            skills = self.home / agent / "skills"
            self.skill(skills / "page")
            self.skill(skills / "mine", "mine")
            (skills / "linked").symlink_to(self.home / "nothing")
        before = self.tree()
        out = self.install("--check", ok=False)
        self.assertTrue(self.tree() == before)  # assertEqual would print every file
        for agent in (".agents", ".claude"):
            self.assertIn(f"{agent}/skills-backup/page.bak-<time>", out)
        self.assertEqual(out.count("the installation renames"), 2)  # not "mine", and not a skill that is only missing

        self.install()
        names = {p.name for p in (self.repo / "skills").iterdir()}
        for agent in (".agents", ".claude"):
            skills = self.home / agent / "skills"
            self.assertEqual({p.name for p in skills.iterdir()}, names | {"mine", "linked"})
            for name in names:
                self.assertEqual(os.readlink(skills / name), str(self.repo / "skills" / name))
            self.assertIn("name: mine", (skills / "mine/SKILL.md").read_text())
            self.assertEqual(os.readlink(skills / "linked"), str(self.home / "nothing"))
            backup, = (self.home / agent / "skills-backup").iterdir()
            self.assertIn("description: mine", (backup / "SKILL.md").read_text())
        self.assertEqual(self.git("status", "--porcelain"), "")

        before = self.tree()
        out = self.install()
        self.assertTrue(self.tree() == before)  # assertEqual would print every file
        for word in ("linked ", "backup ", "removed ", "NOTE"):
            self.assertNotIn(word, out)
        self.assertIn("0 problem(s)", self.install("--check"))

    def test_link_to_all_skills(self):
        """Before 2026-12-30, ~/.agents/skills was a link to the skills folder of the repository."""
        skills = self.home / ".agents/skills"
        repo_skills = {k: v for k, v in self.tree().items() if k.startswith(str(self.repo / "skills"))}
        for target in (str(self.repo / "skills"), "../repos/agent-settings/skills/"):
            shutil.rmtree(skills.parent, ignore_errors=True)
            skills.parent.mkdir()
            skills.symlink_to(target)
            self.assertIn("one link for each skill", self.install("--check", ok=False))
            self.assertTrue(skills.is_symlink())
            self.assertNotIn("backup ", self.install())
            self.assertFalse(skills.is_symlink())
            self.assertEqual(os.readlink(skills / "page"), str(self.repo / "skills/page"))
            self.assertEqual([p.name for p in skills.parent.iterdir()], ["skills"])
            self.assertIn("0 problem(s)", self.install("--check"))
        shutil.rmtree(skills.parent)
        skills.parent.symlink_to(self.repo)  # here a rename would change the repository, and there is no link to remove
        for args in ((), ("--check",)):
            self.assertIn("nothing was changed there", self.install(*args, ok=False))
        self.assertEqual({k: v for k, v in self.tree().items() if k.startswith(str(self.repo / "skills"))}, repo_skills)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_skills_folder_is_a_link(self):
        own = self.home / "dotfiles/skills"
        self.skill(own / "mine", "mine")
        (self.home / ".agents").mkdir()
        (self.home / ".agents/skills").symlink_to(own)
        (self.home / ".claude").mkdir()
        (self.home / ".claude/skills").symlink_to(self.home / "nothing")
        out = self.install(ok=False)
        self.assertIn(".claude/skills is not a folder", out)
        self.assertEqual(os.readlink(self.home / ".agents/skills"), str(own))
        self.assertTrue((own / "mine/SKILL.md").exists())
        self.assertTrue((own / "page/SKILL.md").exists())

    def test_old_backups_and_removed_skills(self):
        old = self.home / ".agents/skills.bak-20261227-120000"
        self.skill(old / "mine", "mine")
        for agent in (".agents", ".claude"):
            skills = self.home / agent / "skills"
            self.skill(skills / "page.bak-20261227-120000")
            (skills / "card").symlink_to(self.repo / "skills/card")
        self.assertEqual(self.install("--check", ok=False).count("is a link to a removed skill"), 2)
        for args in ((), ("--check",)):  # it only tells the user, also the second time, and this is no problem
            out = self.install(*args)
            self.assertIn(f"Codex does not find the skills in {old}: mine", out)
            self.assertEqual(out.count("loads the old backup"), 2)
        self.assertTrue((old / "mine/SKILL.md").exists())
        for agent in (".agents", ".claude"):
            self.assertTrue((self.home / agent / "skills/page.bak-20261227-120000/SKILL.md").exists())
            self.assertFalse((self.home / agent / "skills/card").is_symlink())

    def test_other_file_is_kept(self):
        self.settings.parent.mkdir()
        self.settings.write_text('{"company": 1}')
        self.assertIn("other values for: ", self.install())
        backup, = self.settings.parent.glob("settings.json.bak-*")
        self.assertEqual(backup.read_text(), '{"company": 1}')
        self.settings.write_text("{broken")
        self.assertIn("not valid JSON", self.install(ok=False))
        self.assertEqual(self.settings.read_text(), "{broken")

    def test_changes_and_share(self):
        self.shared.write_text(json.dumps({"model": "a", "statusLine": {"type": "command"}, "theme": "auto",
                                           "permissions": {"allow": ["Bash(ls)"]}}))
        self.local.write_text('private_words = ["x1"]\n[claude.settings]\ntheme = "dark"\n'
                              '[claude.settings.permissions]\nallow = ["Bash(secret)"]\n')
        self.install()
        now = json.loads(self.settings.read_text())
        self.assertEqual((now["theme"], now["permissions"]["allow"]), ("dark", ["Bash(ls)", "Bash(secret)"]))
        self.assertIn("No changes", self.tool("changes"))
        # Claude Code changes values on this machine; then an update brings other shared values
        del now["statusLine"]
        self.settings.write_text(json.dumps(now))
        self.change(self.settings, model="mine", voice={"enabled": True}, theme="light")
        out = self.tool("changes")
        for want in ('"mine"', "voice: (none)", "statusLine: ", '"dark" -> "light"'):
            self.assertIn(want, out)
        self.change(self.shared, model="new", language="en")
        self.assertIn("model: the shared value also changed", self.install())
        now = json.loads(self.settings.read_text())
        self.assertEqual((now["model"], now["language"], now["theme"]), ("mine", "en", "light"))
        self.assertNotIn("statusLine", now)
        self.assertNotIn("written", self.install())
        # only the chosen values go to the shared file, and never a private one
        self.tool("share", "theme", ok=False)
        self.tool("share", "none", ok=False)
        self.assertIn("NOT committed", self.tool("share", "voice", "statusLine"))
        shared = json.loads(self.shared.read_text())
        self.assertEqual((shared["voice"], shared["model"], shared["theme"]), ({"enabled": True}, "new", "auto"))
        self.assertNotIn("statusLine", shared)
        self.assertNotIn("Bash(secret)", self.shared.read_text())
        self.assertNotIn("voice", self.tool("changes"))
        self.assertNotIn("written", self.install())

    def test_private_rules(self):
        self.assertIn("Git ignores", self.sh("python3", "bin/task.py", "rule", "local", "Say  hello"))
        self.sh("python3", "bin/task.py", "rule", "local", "Say bye")
        self.assertEqual((self.repo / "rules.local.md").read_text(), "# Private rules\n1. Say hello\n2. Say bye\n")
        self.assertEqual(self.git("status", "--porcelain"), "")
        r = subprocess.run(["python3", "hooks/task_hook.py", "start", "rules", "--tool", "codex"], cwd=self.repo,
                           env=self.env, input=json.dumps({"cwd": str(self.home)}), capture_output=True, text=True)
        self.assertIn("2. Say bye", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])


class TestPush(InstallBase):
    def setUp(self):
        super().setUp()
        self.install()
        self.git("init", "-q", "--bare", str(self.home / "remote.git"))
        self.git("remote", "add", "origin", str(self.home / "remote.git"))

    def refused(self, *want, args=("main",)):
        out = self.git("push", "-q", "origin", *args, ok=False)
        for w in want:
            self.assertIn(w, out)
        self.assertNotIn(KEY, out)
        self.git("reset", "-q", "--hard", "origin/main")

    def test_push(self):
        self.git("push", "-q", "origin", "main")  # everything in this repository is safe to publish
        note = self.repo / "note.md"
        for text, want in ((f"a\n{KEY}\n", "a password or key: note.md, line 2"),
                           (PASSWORD, "a password or key"), (MAIL, "an email address"),
                           (f"At {WORD.upper()} we", "private word 1: note.md, line 1")):
            note.write_text(text)
            self.commit("note")
            self.refused(want)
        note.write_text("git@github.com:a/b.git me@example.com f(token=False)[0]")
        self.commit("safe")
        self.git("push", "-q", "origin", "main")

        note.write_text(KEY)  # a later commit removes the key, but the push would still send it
        self.commit("add")
        note.write_text("clean")
        self.commit("remove")
        self.refused("note.md, line 1")
        (self.repo / f"{WORD}.txt").write_text("a")
        self.commit("file")
        self.refused("the name of a file")
        self.commit(f"for {WORD}")
        self.refused("private word 1: commit")
        self.env["GIT_AUTHOR_EMAIL"] = MAIL
        self.commit("author")
        self.refused("an email address: commit")
        self.env["GIT_AUTHOR_EMAIL"] = "t@example.com"
        self.refused("branch or tag name", args=(f"main:{WORD}-fix",))
        self.git("tag", "-a", "v1", "-m", KEY)
        self.refused("a password or key: tag", args=("v1",))

        self.git("push", "-q", "origin", "main:other")
        self.git("push", "-q", "origin", ":other")  # deleting a branch sends nothing
        self.local.write_text("private_words = 'x'")
        self.git("push", "-q", "origin", "main:third", ok=False)  # an error stops the push too

    def test_other_hook_folder(self):
        (self.home / "hooks").mkdir()
        self.git("config", "core.hooksPath", str(self.home / "hooks"))
        self.assertIn("core.hooksPath", self.install("--check", ok=False))


if __name__ == "__main__":
    unittest.main()
