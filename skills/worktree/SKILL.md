---
name: worktree
description: Create the git worktree and branch for a code change. Use before the first change to any code in a repository under ~/repos, or when a hook blocks an edit in a main clone.
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/worktree.py:*)
---

# Create a worktree

1. Find the repository's folder name in `~/repos`.
2. In a task folder, run `python3 ~/repos/agent-settings/bin/worktree.py <repo>`. Elsewhere, run `python3 ~/repos/agent-settings/bin/worktree.py <repo> --slug <short-name>`. If the sandbox blocks it, ask for permission to run it outside the sandbox.
3. If the script fails, tell the user why. Do not edit the main clone instead.
4. Read the worktree's `AGENTS.md` or `CLAUDE.md` if it has one, and make all changes in the worktree.
5. If this session cannot edit there without a question, tell the user: in Claude Code, `/add-dir <path>` adds the folder. `p task` adds it for the next session.

Remove a worktree only when the user asks: `git -C ~/repos/<repo> worktree remove <path>`. Never use `--force`: git refuses when there is unsaved work, and the user must decide.
