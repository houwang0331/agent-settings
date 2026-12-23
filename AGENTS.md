# Goal
Source of truth for my agentic designs: global instructions, settings, hooks and scripts for
coding agents (Claude Code, Codex). Pull this repo on any machine and symlink it into place to
get the same setup. This repo is **public on GitHub**. The same conventions as `tool-settings` apply.

This file is about working **on this repo**. It is not the global instructions: those are
`global/AGENTS.md`, which every agent session loads on every project. Edit that file to change how
agents behave everywhere; edit this one to change how agents maintain this repo.

# How it works
- The real files live in this repo. Each machine symlinks the agent's expected config location
  to the file here.
- To change a setting: edit the file in this repo, push. Other machines: pull. The change takes
  effect through the symlink.
- `install.md` is the source of truth for every symlink (repo path → target path)
  and any one-time setup.
- Repo location is assumed to be `~/repos/agent-settings`; hook commands reference it via `$HOME`.

# Layout
- `global/AGENTS.md`: global instructions shared by both agents (one file, two symlinks).
- `skills/<name>/SKILL.md`: global skills shared by both agents (frontmatter `name` matches the
  folder name; no clashes with `~/.claude/skills/synced/` or `~/.codex/skills/.system/`).
  A new skill needs its Claude Code link (see install.md).
- One folder per agent for its own config: `claude/`, `codex/`. Agent-only instructions would go
  here (e.g. `claude/CLAUDE.md` that imports `@~/repos/agent-settings/global/AGENTS.md` plus extras).
- One folder per design (shared by both agents), with its `DESIGN.md`, script and tests,
  e.g. `session-archive/`.
- Name config files so the link is obvious (`claude/settings.json` → `~/.claude/settings.json`).

# Adding a design or config
1. Write the design in `<design>/DESIGN.md`; keep code next to it, with tests.
2. For config: copy the live file into `<agent>/`, back up the original as `<name>.bak`
   (never delete it), then symlink it to the repo file.
3. Verify the agent still loads it (e.g. `/hooks` in Claude Code, `/hooks` in Codex).
4. Add the section to `install.md`.

# Rules (public repo)
- No secrets, tokens, API keys, hostnames, or personal data. Session logs and archives never go in
  this repo (the archive lives in `~/data/agent-audit/`).
- No hardcoded user paths: use `$HOME` / `~`, not `/Users/<name>`.
- Don't symlink files the agent app rewrites with machine-specific paths (e.g. `~/.codex/config.toml`).
- Don't commit OS junk (`.DS_Store`) or generated files (`__pycache__/`).
- Scripts use only the Python standard library, so a new machine needs no installs.
