# Install

Requires `python3` 3.11 or newer (standard library only) and `git`. Clone to exactly `~/repos/agent-settings`: the hooks call the scripts at that path.

```bash
git clone https://github.com/houwang0331/agent-settings.git ~/repos/agent-settings
~/repos/agent-settings/install.sh
```

1. `install.sh` creates links from the agents' folders to this repository, so an edit here takes effect after `git pull`. It writes `~/.claude/settings.json` as a normal file. Run it again after every `git pull`. It renames a file that is in the way to `<name>.bak-<time>`.
2. `install.sh --check` changes nothing and reports problems.
3. `install.sh --move-history` moves the old session archive, `~/data/agent-audit`, to `~/data/agentic-code/session-history`. Close all agent sessions first.
4. Codex runs a new or changed hook only after you trust it. Start Codex, open `/hooks`, and trust them. Do this again whenever `codex/hooks.json` changes.
5. In Claude Code, `/hooks` shows the hooks and `/memory` shows the global instructions.
6. Claude Code asks if you trust a folder that is new to it, and an agent in a new tab waits there. To answer once and not in each session, run `claude` in `~/data/agentic-code` and in each repository, answer yes, and leave with `/exit`. The answer for a repository covers its worktrees. A new project needs one answer in Claude Code and one in Codex.

Do not link `~/.codex/config.toml`: the Codex app rewrites it. Do not replace `~/.claude/skills` itself: the Claude app manages `~/.claude/skills/synced/`.

# Values for one machine

Git ignores these two files in this repository, so an update never changes them:

1. `rules.local.md` has private rules. The start hook adds them to `global/AGENTS.md` in every session. Write the file by hand, or use `/task-rules`.
2. `config.local.toml` has the values that replace or add to the shared ones:

```toml
private_words = ["company name", "project name"]   # a push that contains one of these words is stopped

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

# Before a push

This repository is public. `githooks/pre-push` runs before each push and stops it if a new commit has a password, a key, an email address or one of your `private_words`. It also checks file names, commit messages, authors and branch names. It finds only known forms of passwords and keys, so read your changes too. If it stops for a text that is not real, add that text to `githooks/safe.txt`.

# Use

Talk to the CoS (chief of staff), the agent that manages all tasks. Run this in a Herdr terminal:

```bash
p cos                                                 # open the CoS, or move the view to it
```

It creates tasks, starts and replaces agents, reports their results, and moves your view to an agent when you ask. You can also do everything yourself:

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
| `/task-update` | `$task-update` | Adds new decisions and states to `TASK.md`, and possible knowledge and skills to `candidates.md`. Agents also run it themselves |
| `/task-rules` | `$task-rules` | Saves a rule for the task, the project, all projects, or only this machine |
| `/to-knowledge-skill` | `$to-knowledge-skill` | Proposes what to save from `candidates.md` |
| `/worktree` | `$worktree` | Creates the worktree for a code change |
| `/page` | `$page` | Shows a Markdown file or a picture on the local web page |

The local web page shows every session that runs in Herdr, with its chat and its terminal, and new Markdown files. It needs `herdr`; without it, the page shows only saved sessions. After an update from a version without the page, run `python3 ~/repos/agent-settings/session-history/save_sessions.py all --force` once, so that old sessions get their titles. Open the page the first time with `python3 ~/repos/agent-settings/bin/page.py open`, which gives the browser its key. `page.py show <file.md>` puts any Markdown file on the page.

The design is in `DESIGN.md`. Run the tests with:

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s session-history
```
