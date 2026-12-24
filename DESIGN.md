# Task context design

A new session must continue a task without the user explaining it again, in both Claude Code and Codex.

## Files

```text
~/repos/agent-settings/          public; source of the system
~/projects/<project>/            private git repository, no remote
  AGENTS.md                      goal, code repositories, project rules (CLAUDE.md links to it)
  knowledge/                     facts about this project
  tasks/<task>/
    TASK.md                      goal, then decision (D) and state (S) entries, append-only
    RULES.md                     rules in the user's words, append-only
    candidates.md                possible knowledge (K) and procedures (P), with the result of each
    sessions.json                tool, start, end and processed_until of each session
    worktrees.txt                the task's worktrees
    outputs/                     files worth keeping
~/data/agentic-code/
  knowledge/                     facts for several projects
  session-history/               every session; see session-history/DESIGN.md
  cards/                         pages to read, and open and answered cards
~/wt/<repo>/<project>-<task>/    the task's code
```

## How it works

1. `p task` opens the agent in the task folder. Without a project name, it uses the project that contains the current folder. The start hooks find the task from that folder and load `RULES.md`, `project-rules.md`, the knowledge indexes and `TASK.md`.
2. After each turn, hooks save the session history and record the session in `sessions.json`.
3. `task-update` reads the prompts and replies that are newer than each session's `processed_until`. The time moves forward only after the entries are written, so a failure can repeat events but cannot skip them. There is one time per session, because sessions can run at the same time.
4. If a session has a user request that `task-update` has not processed, the start hook says so.
5. `guard_hook.py` blocks file edits in main clones under `~/repos`. It checks edit tools fully and only common forms of shell commands.

## Reading page and cards

Long text is hard to read in a terminal, so it also appears on a local web page. Short text and questions, such as those of `grill`, stay in the terminal.

1. `page_hook.py` runs when an agent stops. It adds a page for a reply that needs 40 rows of a terminal or has a code block of 10 lines, for a Markdown file that the agent created, and for a changed Markdown file that the reply names. It leaves out hidden folders. The user sees one line with the address, and no window opens.
2. A reply is saved as a copy in `cards/pages/`. A file has no copy: the page shows the file itself and changes when the file changes. The 100 newest pages are kept.
3. `cards/server.py` listens only on 127.0.0.1. It refuses requests without the key in `cards/token`. It also refuses other host names, except those in `cards/hosts` in the data folder. To use the page on a phone, forward the port in a private network such as Tailscale and add the host name there. The server stops after twelve hours without an open page or an open card.
4. HTML in Markdown is shown as text. The two libraries in `cards/vendor/` are copies, so the page needs no network.
5. A card asks one question, with pictures if they help. Agents use it only when the user asks for it. `card.py ask` waits, and prints `CARD ANSWER <id>: {...}`. `task.py pending` finds the answer by that line, so `task-update` can save the decision.

## Limits to know

1. Claude Code cuts off hook text above about 10,000 characters per hook (tested with 2.1.357). There are therefore two start hooks, each with a limit of 9,500 characters. A longer `TASK.md` is reduced to the goal, valid decisions and newest states.
2. Codex keeps 2,500 tokens of hook text by default, so `codex/hooks.json` sets `additionalContextLimit`.
3. Every hook command ends with `|| true`. Python exits with 2 when a script is missing, and both agents treat 2 as "block".
4. The agent chooses what is important, so `task-update` can leave something out. The session history still has it.
