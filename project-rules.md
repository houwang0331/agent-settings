1. A project folder in `~/projects` holds goals, decisions and records. Code stays in `~/repos` and in worktrees under `~/wt`.
2. Follow `RULES.md` first. Never shorten, reword or remove a rule without the user's approval.
3. `TASK.md` is the saved state of the task: valid decisions (`D`), results (`F`), open work in order (`O`) and warnings (`C`). Read the lines in Careful before you start work. An open item "Not tested" is a known gap: test it only when the user asks for it. Lines that left it are in `log.md` with the reason. Read `log.md` only when you need an old line.
4. Change `TASK.md`, `log.md`, `RULES.md` and `sessions.json` only through the `task-update` and `task-rules` skills. Use `task-update` yourself when a piece of work is finished, when the user made an important decision, and at once when you or a subagent found something that cost time. `task-rules` and `to-knowledge-skill` run only when the user calls them.
5. For details that `TASK.md` leaves out, use the `search-sessions` skill. The line's session ID and time, and `sessions.json`, show where to look.
6. Files in a `mem/` folder have knowledge (`K_<name>.md`) or a procedure (`S_<name>.md`). Read one when its title matches the work. New files go into `mem/` of the task. Move one to `mem/` of the project or to `~/data/agentic-code/mem/` only when the user asks for it.
7. Put files worth keeping, such as designs, grill files and reviews, in the task's `outputs/` folder. Each Markdown file there and in `mem/` needs a line in Result of `TASK.md`.
8. If your own memory disagrees with the global rules, the project's `AGENTS.md`, `TASK.md`, `RULES.md` or a file in a `mem/` folder, ask the user which one is correct. If the memory was wrong, correct it.
9. Before the first code change, use the `worktree` skill.
10. A message that starts with `[from CoS]` comes from the agent that manages the tasks for the user, and `[from script]` comes from a program. The user did not write it. If it disagrees with a decision of the user, follow the user and say so.
11. If a request of the user does not fit the goal of this task, say so and suggest giving it to the CoS, the agent that manages the tasks (`p cos`).
