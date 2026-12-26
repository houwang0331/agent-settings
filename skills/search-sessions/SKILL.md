---
name: search-sessions
description: Search past Claude Code and Codex sessions in the local session history (~/data/agentic-code/session-history). Use when the user asks what was done, said, run or decided in an earlier agent session, e.g. "which command did we use to…", "when did I last work on…", "find the session where…".
---

# Search past agent sessions

The session history is written by `session-history/save_sessions.py` in the agent-settings repo
(design: `session-history/DESIGN.md`). It holds every Claude Code and Codex session.

```text
~/data/agentic-code/session-history/
  raw/<tool>/<date>/<session-id>/                exact copy, with secrets removed
  normalized/<date>/<tool>-<session-id>.jsonl    one format for both tools  ← search this
```

Each normalized line is one event:
`{"v","tool","session_id","ts","kind","call_id","name","input","output","is_error","model","cwd"}`

| kind | where the content is |
|---|---|
| `prompt` | `input.text` (what the user typed) |
| `reply`, `thinking` | `output` |
| `tool_call` | `name`, `input`; shell commands are always in `input.command` |
| `tool_result` | `output`, `is_error`; joined to its call by `call_id` |
| `tokens` | `input` (usage numbers) |
| `meta`, `unknown` | bookkeeping; `unknown` keeps the original record in `input.raw`, and the summary after a compact is in `input.summary` of a `meta` event |

## Steps

1. Refresh the session history first, so the current and recent sessions are included:
   `python3 ~/repos/agent-settings/session-history/save_sessions.py all`
2. Narrow by date folder and `cwd` before reading content; files can be large.
3. Search with `grep` to find files, then `jq` to read the matching events.
4. Report the session (tool, date, `cwd`, session id) with each finding. Quote commands exactly.
   Secrets show as `[REDACTED]`; never try to recover them from elsewhere.

## Recipes

```bash
A=~/data/agentic-code/session-history/normalized

# sessions that mention a word, newest first
grep -l -i 'neovim' $A/*/*.jsonl | sort -r

# every shell command run in a project
cat $A/*/*.jsonl | jq -r 'select(.kind=="tool_call" and .input.command and (.cwd|test("tool-settings"))) | "\(.ts)  \(.input.command)"'

# what the user asked in each session on a day
cat $A/2026-11-07/*.jsonl | jq -r 'select(.kind=="prompt") | "\(.tool) \(.session_id[0:8])  \(.input.text[0:120])"'

# failed tool calls, with the command that failed
for f in $A/*/*.jsonl; do jq -s -r '(map(select(.kind=="tool_call")) | INDEX(.call_id)) as $c
  | .[] | select(.kind=="tool_result" and .is_error) | "\(.ts)  \($c[.call_id].name)  \($c[.call_id].input.command // "")"' "$f"; done
```
