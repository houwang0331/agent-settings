# Install

Clone this repo, then symlink each config to where the agent expects it.
Edit the files in this repo; changes take effect immediately on every machine after `git pull`.

```bash
git clone https://github.com/houwang0331/agent-settings.git ~/repos/agent-settings
REPO=~/repos/agent-settings
```
Clone it to exactly `~/repos/agent-settings`: the hook commands call the scripts at that path.
Requires `python3` (standard library only).

## Global instructions
File: `global/AGENTS.md` → `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`
(the instructions both agents load in every session, on every project)

```bash
mkdir -p ~/.claude ~/.codex
for t in ~/.claude/CLAUDE.md ~/.codex/AGENTS.md; do
  [ -e "$t" ] && mv "$t" "$t.bak"
  ln -s "$REPO/global/AGENTS.md" "$t"
done
```
If a backup had instructions you want to keep, merge them into `global/AGENTS.md`.
Make sure there is no `~/.codex/AGENTS.override.md`: Codex would read it instead.
Verify: `/memory` in Claude Code lists `~/.claude/CLAUDE.md` as user memory.

## Skills
Folder: `skills/<name>/SKILL.md` (global skills shared by both agents)
- Codex: `skills/` → `~/.agents/skills` (the whole folder)
- Claude Code: `skills/<name>` → `~/.claude/skills/<name>` (one link per skill; don't replace
  `~/.claude/skills` itself, the Claude app manages `~/.claude/skills/synced/`)

```bash
[ -e ~/.agents/skills ] && mv ~/.agents/skills ~/.agents/skills.bak
mkdir -p ~/.agents && ln -s "$REPO/skills" ~/.agents/skills

mkdir -p ~/.claude/skills
for d in "$REPO"/skills/*/; do
  n=$(basename "$d")
  [ -L ~/.claude/skills/$n ] || ln -s "${d%/}" ~/.claude/skills/$n
done
```
After pulling a **new** skill, rerun the Claude Code loop (Codex picks it up through the folder link).
Don't use `~/.codex/skills`: Codex keeps its built-in skills in `~/.codex/skills/.system`.
Verify: the skill appears in Claude Code's skill list and in Codex's `/skills`.

## Session archive
Design: `session-archive/DESIGN.md`. Saves every Claude Code and Codex session to
`~/data/agent-audit/` (a redacted raw copy plus one normalized format).
The hooks below run it at the end of every turn and session. Nothing to link for the script itself.

Back up the existing logs once per machine (Claude deletes its own after ~30 days):
```bash
python3 "$REPO/session-archive/archive_sessions.py" all
```
Check it: `tail ~/data/agent-audit/archive.log` (each line shows the `unknown` count;
a rising count means a log format changed). Run the tests with
`python3 -m unittest discover -s "$REPO/session-archive"`.

## Claude Code
Config file: `claude/settings.json` → `~/.claude/settings.json` (theme, archive hooks, status line)

```bash
mkdir -p ~/.claude
[ -e ~/.claude/settings.json ] && mv ~/.claude/settings.json ~/.claude/settings.json.bak
ln -s "$REPO/claude/settings.json" ~/.claude/settings.json
```
If the backup had settings you want to keep, merge them into `claude/settings.json`.
Changing settings inside Claude Code (e.g. `/config`) writes through the link into this repo,
so check `git diff` before committing.
Verify: run `/hooks` in Claude Code and look for the `Stop` and `SessionEnd` hooks.

The status line (`claude/statusline.py`) shows the model, effort, context window use, and 5-hour and 7-day
plan usage. `settings.json` calls it by path, so there is nothing to link.

## Codex
Config file: `codex/hooks.json` → `~/.codex/hooks.json` (archive hooks)

```bash
mkdir -p ~/.codex
[ -e ~/.codex/hooks.json ] && mv ~/.codex/hooks.json ~/.codex/hooks.json.bak
ln -s "$REPO/codex/hooks.json" ~/.codex/hooks.json
```
Codex runs a new or changed hook only after you trust it: start Codex, open `/hooks`, and trust them.
Do this again whenever `codex/hooks.json` changes.
Don't link `~/.codex/config.toml`: the Codex app rewrites it with machine-specific paths.
