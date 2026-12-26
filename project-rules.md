1. A project folder in `~/projects` holds goals, decisions and records. Code stays in `~/repos` and in worktrees under `~/wt`.
2. Follow `RULES.md` first. Never shorten, reword or remove a rule without the user's approval.
3. `TASK.md` is the saved state of the task. Entries are only appended. A decision that names "Replaces D1" makes D1 invalid. The newest state (`S`) entry is the current one.
4. Change `TASK.md`, `RULES.md`, `candidates.md` and `sessions.json` only through the `task-update`, `task-rules` and `to-knowledge-skill` skills. Use `task-update` yourself when a piece of work is finished or the user made an important decision. The other two run only when the user calls them.
5. For details that `TASK.md` leaves out, use the `search-sessions` skill. The entry's session ID and time, and `sessions.json`, show where to look.
6. Read a knowledge file when its title in an index matches the work.
7. Put files worth keeping, such as designs, grill files and reviews, in the task's `outputs/` folder.
8. If your own memory disagrees with `TASK.md`, `RULES.md` or a knowledge file, ask the user which one is correct. If the memory was wrong, correct it.
9. Before the first code change, use the `worktree` skill.
10. A message that starts with `[from CoS]` comes from the agent that manages the tasks for the user, and `[from script]` comes from a program. The user did not write it. If it disagrees with a decision of the user, follow the user and say so.
11. If a request of the user does not fit the goal of this task, say so and suggest giving it to the CoS, the agent that manages the tasks (`p cos`).
