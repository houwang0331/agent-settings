# Install

Requires `python3` 3.11 or newer (standard library only) and `git`. Clone to exactly `~/repos/agent-settings`: the hooks call the scripts at that path.

```bash
git clone https://github.com/houwang0331/agent-settings.git ~/repos/agent-settings
~/repos/agent-settings/install.sh
```

1. `install.sh` creates links from the agents' folders to this repository, so an edit here takes effect after `git pull`. It writes `~/.claude/settings.json` as a normal file. It adds the status line of Codex to `~/.codex/config.toml` once, and changes no other value there. Run it again after every `git pull`. It renames a file that is in the way to `<name>.bak-<time>`. The skills that this machine already has stay, see below.
2. `install.sh --check` changes nothing and reports problems. It names each file and each skill that the installation would rename.
3. `install.sh --move-history` moves the old session archive, `~/data/agent-audit`, to `~/data/agentic-code/session-history`. Close all agent sessions first.
4. Codex runs a new or changed hook only after you trust it. Start Codex, open `/hooks`, and trust them. Do this again whenever `codex/hooks.json` changes.
5. In Claude Code, `/hooks` shows the hooks and `/memory` shows the global instructions.
6. Claude Code asks if you trust the folder in which it starts, so a new project needs one answer in Claude Code and one in Codex. An agent in a new tab waits there until you answer. For the data folder, Claude Code does not ask: `install.sh` writes `~/data/agentic-code` into `permissions.additionalDirectories` in `~/.claude/settings.json`. `p task` gives Claude Code the project and the worktrees of the task with `--settings`, for this session only, and Claude Code does not ask about them either. One exception: it asks about a repository that has its own skills, commands or subagents in `.claude/`, because they can run commands. Run `claude` once in this repository in `~/repos`, answer yes, and leave with `/exit`; the answer also covers its worktrees. If the `command` in `config.local.toml` has its own `--settings`, `p task` uses `--add-dir`, and Claude Code asks about each folder that you do not trust yet. If the command is a wrapper that adds `--settings` itself, one of the two is ignored.

Do not link `~/.codex/config.toml`: the Codex app rewrites it. To turn the status line of this repository off or on, type `/statusline` in Codex and choose a status line provider. Keep `[mcp_servers.codex-statusline]` in the file, because `install.sh` adds the status line again if this part is missing. Do not replace `~/.claude/skills` itself: the Claude app manages `~/.claude/skills/synced/`.

# Skills that the machine already has

`install.sh` links each skill of this repository separately, into `~/.claude/skills` for Claude Code and into `~/.agents/skills` for Codex. Your own skills there stay as they are, and both agents still find them.

1. If one of your skills has the same folder name as a skill of this repository, such as `page`, `install.sh` moves yours to `~/.claude/skills-backup/page.bak-<time>` or `~/.agents/skills-backup/page.bak-<time>`. To use both, give yours another folder name and another `name` in its `SKILL.md`, and move it back.
2. Before 2026-12-30, `install.sh` linked all of `~/.agents/skills` and renamed your folder to `~/.agents/skills.bak-<time>`. Codex does not find the skills in that folder. `install.sh` tells you if it exists. Move the skills that you need back to `~/.agents/skills` after you ran the new `install.sh`.
3. After a new skill is added to this repository, run `install.sh` again for both agents.

# Values for one machine

Git ignores these two files in this repository, so an update never changes them:

1. `rules.local.md` has private rules. The start hook adds them to `global/AGENTS.md` in every session. Write the file by hand, or use `/task-rules`.
2. `config.local.toml` has the values that replace or add to the shared ones:

```toml
private_words = ["company name", "project name"]   # a push that contains one of these words is stopped
tailscale_login = "you@example.com"                # optional: open the page on your phone, see below

[claude]
command = "company-wrapper claude"                 # used by `p task` and the page

[claude.settings]                                  # added to claude/settings.json; run install.sh after a change
theme = "dark"
```

Claude Code writes its own changes, for example from `/config`, into `~/.claude/settings.json`. An update keeps them on this machine. To see them, and to put one into the shared settings:

```bash
python3 ~/repos/agent-settings/bin/settings.py changes
python3 ~/repos/agent-settings/bin/settings.py share theme
```

# Open the page on a phone

This is optional and off by default. Without it, only this computer can open the page. It needs Tailscale on this computer and on the phone, with the same login.

1. Run `tailscale whois $(tailscale ip -4)` to see your login. It is the name under "User".
2. Add the login at the top of `config.local.toml`, before the first line in `[ ]`:

   ```toml
   tailscale_login = "you@example.com"
   ```

3. Write the names of this computer in Tailscale in `~/data/agentic-code/web/hosts`, one per line: the short name, such as `my-computer`, and the full name, such as `my-computer.example.ts.net`.
4. Run this once. It also works after a restart of the computer:

   ```bash
   tailscale serve --bg --http=80 8377
   ```

5. Open `http://my-computer/` on the phone. It needs no key.

The address starts with `http`, but Tailscale encrypts the connection between the two devices. To stop, run `tailscale serve --http=80 off` and remove `tailscale_login`. `tailscale serve --tcp` does not work here, because it does not send the login. With this setting, every program and every user account on this computer can open the page without the key, so use it only on a computer that you do not share.

# Before a push

This repository is public. `githooks/pre-push` runs before each push and stops it if a new commit has a password, a key, an email address or one of your `private_words`. It also checks file names, commit messages, authors and branch names. It finds only known forms of passwords and keys, so read your changes too. If it stops for a text that is not real, add that text to `githooks/safe.txt`.

# Use

Talk to the CoS (chief of staff), the agent that manages all tasks. Run this in a Herdr terminal:

```bash
p cos                                                 # open the CoS, or move the view to it
```

It discusses with you, creates tasks, sends your instructions, and starts and replaces agents. You read the answers of the agents in their own sessions: a red dot on the page shows each session that needs you, and `p status` shows the same in words. You can also do everything yourself:

```bash
p project anki-make                                   # create a project in ~/projects/<half year>
p task anki-make fix-export --goal "Keep audio files" # create a task and open the default agent
p task fix-export                                     # the same, from a folder inside the project
p task anki-make fix-export --codex                   # open the same task in Codex
p task anki-make new-task --session 05aa6518          # start a task from an earlier session
p task anki-make fix-export --tab "Fix the two tests" # open it in a new Herdr tab with this first message
p task anki-make fix-export --no-code --tab "Review"  # an agent that may not change code, next to one that does

p status                                              # projects, tasks, running sessions with their IDs, and waiting work
p status --all                                        # also those that were not used for a long time
p show anki-make fix-export                           # move the view to this agent
p send 05aa6518 --message "Also fix the images"       # more work for an agent that runs
p end 05aa6518                                        # save the state of a session and end it; the task stays
p replace anki-make fix-export --agent codex          # the same, and continue the task in a new session
p ask "Why do we keep the audio files?"               # search all decisions, files and old sessions
```

`config.toml` sets the default agent, the command, model and effort of each agent, and the limits: how many agents work at the same time, when a full session is replaced, and how long lists show a project or task. `config.local.toml` replaces them on one machine.

| Claude Code | Codex | What it does |
|---|---|---|
| `/task-update` | `$task-update` | Adds decisions, results, open work and warnings to `TASK.md`, and moves lines that are done to `log.md`. Agents also run it themselves |
| `/task-rules` | `$task-rules` | Saves or removes a rule for the task, the project, all projects, or only this machine |
| `/to-knowledge-skill` | `$to-knowledge-skill` | Turns a procedure, a file `S_<name>.md` in a `mem/` folder, into a skill |
| `/worktree` | `$worktree` | Creates the worktree for a code change |
| `/page` | `$page` | Writes an HTML page for you to read, from a Markdown file or from a request |

Agents write knowledge into files `K_<name>.md` and procedures into files `S_<name>.md`, in the folder `mem/` of the task. If other tasks can use a file, move it to `mem/` of the project, or to `~/data/agentic-code/mem/` for all projects. New sessions there see its title.

The local web page shows every session that runs in Herdr, with its chat and its terminal. It needs `herdr`; without it, the page shows only saved sessions. After an update from a version without the page, run `python3 ~/repos/agent-settings/session-history/save_sessions.py all --force` once, so that old sessions get their titles. Open the page the first time with `python3 ~/repos/agent-settings/bin/page.py open`, which gives the browser its key.

"Changes" next to "Chat" and "Terminal" shows the code that the agent changed in the worktree of its task, and follows the agent while it works. It needs a window wider than 860 pixels. Click a line number, or select lines and press "Comment on this text", to write a comment. "Send" sends all comments to the agent in one message. If the task has several worktrees, choose one at the top.

The tab "Pages" shows the HTML pages that agents wrote for you, the newest first, with a search. They are in `~/data/agentic-code/web/pages`. Press "Chat", or select text and press "Chat about this text", to ask a question about the page or to ask for a change. The conversation is not saved. "Undo last change" brings back the version before the last change, and "Delete" in the list removes a page permanently. Older versions listed Markdown files in `pages/index.json`; you can delete this file.

The design is in `DESIGN.md`. Run the tests with:

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s session-history
```
