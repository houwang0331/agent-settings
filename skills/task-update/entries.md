# Which entries to write

`TASK.md` is the memory of a task. A new session knows only what is in it, so write what that session needs to continue the work.
The record marks who wrote each message. USER is the user. COS is the agent that manages the tasks for the user. SCRIPT is a program. AGENT is the agent of the session.

1. `D`: a decision that the user made or accepted. Add the reason if it is known. If it changes an earlier decision, set `replaces` to that ID. If COS made the decision and the user did not, add `"by": "cos"`. Such a decision can never replace one of the user.
2. `S`: the state of the work at the end of the record: what is finished, what fails, what is still open, and the next step.
3. `K`: a possible knowledge item: a fact that would change future work in another task or project, and that is hard to find again.
4. `P`: a possible procedure: steps that worked and are likely to be used again.

Leave out what `TASK.md` already says. Keep each entry to one or two sentences. Write as many entries as the content needs, and none if nothing important changed. Never write a secret or `[REDACTED]` text. Do not write that a task is finished unless the user said so.

`ts` is the time of the event that the entry comes from, copied exactly from the record. `session` is the session ID in the record.

```json
{"entries": [
  {"type": "D", "text": "Keep the old file format, because users have old decks.", "session": "05aa6518", "ts": "2026-12-23T14:40:00.000Z", "replaces": "D1"},
  {"type": "S", "text": "Export works for one deck. Two image tests fail. Next: fix the image size.", "session": "05aa6518", "ts": "2026-12-23T14:52:00.000Z"}
]}
```
