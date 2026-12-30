# Which changes to make

`TASK.md` is the memory of a task. A new session knows only what is in it. A line belongs in it only if a new session without it would do something wrong, ask the user again, or repeat work. If Git or a file already has the information, write only the path.
The record marks who wrote each message. USER is the user. COS is the agent that manages the tasks for the user. SCRIPT is a program. AGENT is the agent of the session. SUBAGENT is the final report of an agent that AGENT started.

You do not write `TASK.md`. You send changes, and a script makes them. A line that you do not name stays.

| Part | What it holds |
|---|---|
| `D` Decisions | A decision that the user made or accepted, with its reason. Leave out an approval for one action (commit, merge, push, delete), a repetition of the goal, and details that a design file has. |
| `F` Result | A file in `outputs/` or `mem/` with its path and its conclusion, or a finding of the agent or a subagent. Write only what stays true. "Not committed" belongs in Open. |
| `O` Open | What is left, in order. Start with who acts, "User:" or "Agent:", or with "Not tested:". |
| `C` Careful | What failed, and facts that cost time and that a new session could meet again. |

1. **Remove what is not true any more.** Read each line in Open and Careful. Remove an `O` line when it is done, and a `C` line when it is not true any more. Remove an `F` line only if it is wrong or its file is replaced. Give the reason in each case. The line moves to `log.md`.
2. A decision leaves only when a new one replaces it: set `replaces` to its ID.
3. If COS made a decision and the user did not write it here, add `"by": "cos"`. If such a decision replaces another one, `user_words` must have the exact words of the user from the message of COS. Never write these words yourself. If they are missing, do not replace the decision, and add an `O` line for the user.
4. Everything that an agent or a subagent spent time to find out gets a line. "We tried this, and it does not work" is also a finding. One or two sentences are one line. Longer knowledge is a file `mem/K_<name>.md`, and a procedure is `mem/S_<name>.md`. The first line of the file is a title that says what the file is about.
5. Each Markdown file in `outputs/` and `mem/` needs its path in `TASK.md`, written as `outputs/<name>.md` or `mem/<name>.md`. Without it, the script refuses the save.
6. Keep each line to one or two sentences. An empty list is valid if nothing important changed. Never write a secret or `[REDACTED]` text. Do not write that a task is finished unless the user said so.

`ts` is the time of the event that a change comes from, copied exactly from the record. `session` is the session ID in the record. `before` puts a line of Open before another one.

```json
{"changes": [
  {"add": "D", "text": "Keep the old file format, because users have old decks.", "session": "05aa6518", "ts": "2026-12-23T14:40:00.000Z", "replaces": "D1"},
  {"add": "F", "text": "outputs/result.md: export works for one deck.", "session": "05aa6518", "ts": "2026-12-23T14:52:00.000Z"},
  {"remove": "O1", "reason": "done: the export is built", "session": "05aa6518", "ts": "2026-12-23T14:52:00.000Z"},
  {"add": "O", "text": "Agent: fix the image size; two image tests fail.", "before": "O2", "session": "05aa6518", "ts": "2026-12-23T14:52:00.000Z"},
  {"change": "O2", "text": "User: decide about commit and merge.", "session": "05aa6518", "ts": "2026-12-23T14:52:00.000Z"}
]}
```
