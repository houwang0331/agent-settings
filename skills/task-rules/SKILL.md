---
name: task-rules
description: Save an important rule in the user's own words, for this task, this project or all projects. Runs only when the user calls it.
disable-model-invocation: true
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/task.py:*)
---

# Save a rule

1. Take the rule from the user's message. If there is none, ask for it. Keep the user's words; correct only spelling.
2. If the user did not say where it applies, ask, with this numbered list: `1. This task`, `2. This project`, `3. All projects, public in the shared repository`, `4. All projects, private on this machine`, `5. Chat about it`.
3. Read the existing rules in that place. If the new rule disagrees with one, ask the user if it replaces that rule.
4. Save it. Use `--replaces R<n>` only for a task or project rule that the user agreed to replace.

```bash
python3 ~/repos/agent-settings/bin/task.py rule task "<rule>"
python3 ~/repos/agent-settings/bin/task.py rule project "<rule>" --replaces R2
python3 ~/repos/agent-settings/bin/task.py rule global "<rule>"
python3 ~/repos/agent-settings/bin/task.py rule local "<rule>"
```

5. A global rule goes into `agent-settings/global/AGENTS.md`, which is public. Save a rule with private details with `rule local`, in `rules.local.md`, which Git ignores. The script changes the main clone directly, because both agents read the file there. Tell the user that a change of the public file is not committed.
6. If a script could check the rule before each action, say so in one sentence: a hook is more reliable than text.
7. Follow the rule from now on.
