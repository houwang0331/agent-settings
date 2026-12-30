---
name: to-knowledge-skill
description: Turn a saved procedure, a file S_<name>.md in a mem/ folder, into a real skill. Runs only when the user calls it.
disable-model-invocation: true
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/task.py:*)
---

# Turn a procedure into a skill

1. If the user named no file, list the files `S_*.md` in `mem/` of this task, in `mem/` of the project and in `~/data/agentic-code/mem/`, each with its first line. If there are none, tell the user and stop. If there are several, ask which one, with a numbered list.
2. Read the file and the names of the existing skills. If a skill already covers it, tell the user, and suggest a change of that skill.
3. Ask where the skill belongs. Suggest `~/repos/agent-settings/skills/` if it is general and has no private details, because that repository is public. Suggest the skills folder of a code repository if it is for one repository.
4. Use the `worktree` skill for the repository, then write `skills/<name>/SKILL.md` there. `agent-settings` and `tool-settings` accept changes only from a task of the project with the same name. In another task, tell the user to open one there, and stop.
5. Do not commit the skill until the user asks. A new skill in `agent-settings` needs `install.sh` after it is merged.
6. The `S_` file stays until the skill is merged. Then ask the user if you may delete it. If the user agrees, delete it, and remove its line from `TASK.md` with `python3 ~/repos/agent-settings/bin/task.py remove <ID> "now the skill <name>"`.
