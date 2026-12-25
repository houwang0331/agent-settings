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

## The page

The page is a thin layer on the terminals of Herdr. The agents run in Herdr as before, and the page does not change how the terminal works. `lib/herdr.py` is the only file that knows Herdr.

1. The list shows projects, tasks and the sessions that run, sorted by their start time, the newest first. An ended session is not in the list, but the address of its responses still opens for 30 days. A red dot marks a session that waits for an answer or has an unread response. A response is read when the user opens it on the page, or sends the next message in that session.
2. The chat comes from the session history, so there is no second copy of the responses. The history is saved when a turn ends, so the chat does not show a response while the agent still writes it.
3. `page_hook.py` runs when a session starts and after each turn. It writes the terminal of the session to `cards/terminals.json`. An agent without this hook, such as pi, shows only its terminal screen. A session that an agent starts itself does not take the terminal.
4. The page reads only the visible part of a terminal. Reading more moves the user's own view of the terminal.
5. Before it sends a message, the page checks the input field of the terminal. If the field has text, or a menu is open, it asks the user first. It knows only fields that start with `❯` or `›`.
6. Before it sends a number, Enter, Space or Tab, the page checks that the question on the screen is still the one that the user saw. Otherwise it sends nothing.
7. The user can comment on several selected parts of the responses. The browser keeps the comments until they are sent. They go to the agent as one message, each one under its quoted text.
8. The "+" next to a task starts an agent in it. The server runs `p task <project> <task> --agent <name>` in a new Herdr tab, so the page and the terminal use the same command. The tab opens in the workspace where a session of the project runs, or in the workspace with the project's name. The user's own view does not change. The page can start only the agents in `config.toml` and `config.local.toml`.
9. `page_hook.py` also adds a page for a Markdown file that the agent created, and for a changed Markdown file that the reply names. It leaves out hidden folders. The Files page has the same structure as the list of sessions. It also shows `TASK.md`, `RULES.md` and the Markdown files in `outputs/` of every task, without an entry in its index. A file belongs to the task of its folder or worktree, otherwise to the task of the session that wrote it. The page shows the file itself, and the last changed file is first. The index keeps the 100 newest files. For a long reply or a new file, the terminal shows one line with the address.
10. `cards/server.py` listens only on 127.0.0.1. It refuses requests without the key in `cards/token`, because the page can control the agents. It also refuses other host names, except those in `cards/hosts` in the data folder. To use the page on a phone, forward the port in a private network such as Tailscale, add the host name there, and scan the code under "Connect a phone". The code contains the key.
11. The server runs until the computer restarts or `card.py stop`. The hooks start it again.
12. HTML in Markdown is shown as text. The libraries in `cards/vendor/` are copies, so the page needs no network.
13. A card asks one question, with pictures if they help. Agents use it only when the user asks for it. `card.py ask` waits, and prints `CARD ANSWER <id>: {...}`. `task.py pending` finds the answer by that line, so `task-update` can save the decision.

## Limits to know

1. Claude Code cuts off hook text above about 10,000 characters per hook (tested with 2.1.357). There are therefore two start hooks, each with a limit of 9,500 characters. A longer `TASK.md` is reduced to the goal, valid decisions and newest states.
2. Codex keeps 2,500 tokens of hook text by default, so `codex/hooks.json` sets `additionalContextLimit`.
3. Every hook command ends with `|| true`. Python exits with 2 when a script is missing, and both agents treat 2 as "block".
4. The agent chooses what is important, so `task-update` can leave something out. The session history still has it.
