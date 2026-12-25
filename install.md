# Install

Requires `python3` 3.11 or newer (standard library only) and `git`. Clone to exactly `~/repos/agent-settings`: the hooks call the scripts at that path.

```bash
git clone https://github.com/houwang0331/agent-settings.git ~/repos/agent-settings
~/repos/agent-settings/install.sh
```

1. `install.sh` creates links from the agents' folders to this repository, so an edit here takes effect after `git pull`. Run it again after a new skill is added. It renames a file that is in the way to `<name>.bak-<time>`; if that backup has content you want to keep, copy it into the file in this repository.
2. `install.sh --check` changes nothing and reports problems.
3. `install.sh --move-history` moves the old session archive, `~/data/agent-audit`, to `~/data/agentic-code/session-history`. Close all agent sessions first.
4. Codex runs a new or changed hook only after you trust it. Start Codex, open `/hooks`, and trust them. Do this again whenever `codex/hooks.json` changes.
5. In Claude Code, `/hooks` shows the hooks and `/memory` shows the global instructions.

Changing settings inside Claude Code (for example with `/config`) writes through the link into this repository, so check `git diff` before a commit. Do not link `~/.codex/config.toml`: the Codex app rewrites it. Do not replace `~/.claude/skills` itself: the Claude app manages `~/.claude/skills/synced/`.

# Use

```bash
p project anki-make                                   # create a project
p task anki-make fix-export --goal "Keep audio files" # create a task and open the default agent
p task fix-export                                     # the same, from a folder inside the project
p task anki-make fix-export --codex                   # open the same task in Codex
p task anki-make new-task --session 05aa6518          # start a task from an earlier session
```

`config.toml` sets the default agent, and the command, model and effort of each agent. To change a value on one machine only, for example to start a wrapper, write it in `config.local.toml`. Git ignores that file. `p task` and the "+" button on the page use both files.

| Claude Code | Codex | What it does |
|---|---|---|
| `/task-update` | `$task-update` | Adds new decisions and states to `TASK.md`, and possible knowledge and skills to `candidates.md` |
| `/task-rules` | `$task-rules` | Saves a rule for the task, the project or all projects |
| `/to-knowledge-skill` | `$to-knowledge-skill` | Proposes what to save from `candidates.md` |
| `/worktree` | `$worktree` | Creates the worktree for a code change |
| `/card` | `$card` | Shows a Markdown file, or a question with pictures, on the local web page |

The local web page shows every session that runs in Herdr, with its chat and its terminal, and new Markdown files. It needs `herdr`; without it, the page shows only saved sessions. After an update from a version without the page, run `python3 ~/repos/agent-settings/session-history/save_sessions.py all --force` once, so that old sessions get their titles. Open the page the first time with `python3 ~/repos/agent-settings/bin/card.py open`, which gives the browser its key. `card.py show <file.md>` puts any Markdown file on the page.

The design is in `DESIGN.md`. Run the tests with:

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s session-history
```
