# Session history design

A script saves a permanent copy of every Claude Code and Codex session, in one shared format, in place of the audit hooks.
Claude deletes its own logs after about 30 days. Codex keeps its logs until you delete them. The native formats are described in [Details](#details).

## Layout

```text
~/data/agentic-code/session-history/
  raw/<tool>/<date>/<session-id>/                exact copy, with secrets removed
  normalized/<date>/<tool>-<session-id>.jsonl    one format for both tools
```

## Normalized format

Each line is one event:

```json
{"v":4, "tool":"claude|codex", "session_id":"", "ts":"", "kind":"prompt|reply|thinking|tool_call|tool_result|tokens|meta|unknown", "call_id":"", "name":"", "input":{}, "output":"", "is_error":false, "model":"", "cwd":""}
```

- Shell commands are always stored in `input.command`.
- Record types the script doesn't recognize become `kind: "unknown"`, with the original record attached.
- Events of a subagent also have `"subagent": true`. The title of a session is a `meta` event with `input.title`.
- The summary that Claude Code adds after a compact is a `meta` event with `input.summary`, because the user did not write it.
- A message that the user sends while Claude Code works is an `attachment` record with the type `queued_command` and the origin `human`. It is a `prompt`, with the time when the user sent it.
- Claude Code runs the Stop hook before it writes the last response to its log. The script then takes that response from the hook payload.
- `v` goes up whenever the format changes.

## Details

The script reads these native files:

| | Claude Code | Codex |
|---|---|---|
| Log file | `~/.claude/projects/<cwd>/<id>.jsonl` | `~/.codex/sessions/<y>/<m>/<d>/rollout-*-<id>.jsonl` |
| Extra files | `<id>/subagents/`, `<id>/tool-results/` | none; subagent data is in the same file |
| Tool call | `assistant` record → `tool_use{id, name, input}` | `response_item` → `custom_tool_call` or `function_call` |
| Tool result | `user` record → `tool_result{tool_use_id}` | `*_output{call_id}` |
| Shell command | `input.command` | inside the JS `input` of `exec`, in `tools.exec_command(...)` |
| Reasoning | readable `thinking` | encrypted, so it is skipped |
| Log path in the hook payload | `transcript_path` | `transcript_path` |

The main risk is that either tool changes its log format. If that happens, the exact copy still has everything, and the `unknown` count shows the change.
