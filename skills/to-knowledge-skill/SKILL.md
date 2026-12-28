---
name: to-knowledge-skill
description: Turn the candidates that task-update collected into saved knowledge or skills, after the user approves each one. Runs only when the user calls it.
disable-model-invocation: true
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/task.py:*)
---

# Turn candidates into knowledge or skills

1. Run `python3 ~/repos/agent-settings/bin/task.py candidates`. If there are none, tell the user and stop. Do not read the session history again; use `search-sessions` only when a candidate needs one missing detail.
2. Read the project's `knowledge/index.md`, `~/data/agentic-code/knowledge/index.md` and the names of the existing skills, so that you do not propose something that exists.
3. For each candidate, prepare a proposal:
   1. Knowledge about this project only: scope `project`.
   2. Knowledge that several projects can use: scope `shared`.
   3. A procedure: a skill. Suggest `~/repos/agent-settings/skills/` if it is general and has no private details, because that repository is public. Suggest the code repository's own skills folder if it is for one repository.
   4. Not worth saving: suggest to reject it, with the reason.
4. Show all proposals in one numbered list, one line each. Then ask about them one at a time: `1. (Recommended) <proposal>`, `2. <the best alternative>`, `3. Reject`, `4. Chat about it`.
5. Save each approved item, and only those.

```bash
python3 ~/repos/agent-settings/bin/task.py knowledge shared "<title that says what the fact is>" <<'TEXT'
<the fact, how it was found, and when it applies>
TEXT
```

   For a skill, use the `worktree` skill for the repository, then write `skills/<name>/SKILL.md` there. Do not commit it until the user asks. `agent-settings` and `tool-settings` accept changes only from a task of the project with the same name. In another task, tell the user to open one there, and leave the candidate without a result. A new skill in `agent-settings` needs `install.sh` after it is merged.
6. Record each result, so that it is not proposed again:

```bash
python3 ~/repos/agent-settings/bin/task.py mark K1 "saved: <path>"
python3 ~/repos/agent-settings/bin/task.py mark P2 "rejected: <reason>"
```
