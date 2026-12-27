# Task context design

A new session must continue a task without the user explaining it again, in both Claude Code and Codex.

## Files

```text
~/repos/agent-settings/          public; source of the system
~/projects/<half year>/<project>/   private git repository, no remote; for example 2026H2/anki-make
  AGENTS.md                      goal, code repositories, project rules (CLAUDE.md links to it)
  knowledge/                     facts about this project
  tasks/<task>/
    TASK.md                      goal, then decision (D) and state (S) entries, append-only
    RULES.md                     rules in the user's words, append-only
    candidates.md                possible knowledge (K) and procedures (P), with the result of each
    sessions.json                tool, start, end and processed_until of each session
    worktrees.txt                the task's worktrees
    outputs/                     files worth keeping
~/projects/cos/                  the CoS: a project and a task in one folder, with the same files as a task
~/data/agentic-code/
  knowledge/                     facts for several projects
  session-history/               every session; see session-history/DESIGN.md
  context/                       how full the context of each Claude Code session is, written by the status line
  saving/                        one lock for each task, so that only one background save runs
  watch/                         work that waits, the state and the log of the script that watches the agents
  claude-settings.json           what the last install wrote to ~/.claude/settings.json
  cards/                         the data of the page (its first version had question cards): its key, the list of files, and which responses are read
~/wt/<repo>/<project>-<task>/    the task's code
```

Projects and repositories go into the folder of the half year when they started, and never move. One that is used all the time, such as `agent-settings`, stays directly in `~/projects` or `~/repos`. Each name is used once, so commands need only the name. `tasklib.projects()` and `tasklib.tasks()` are the only code that knows these folders.

Lists show a project for 100 days and a task for 30 days after the last use. There is no "finished" status that someone must maintain, and nothing is deleted. `p status --all` shows everything, and `p ask` always searches everything.

## How it works

1. `p task` opens the agent in the task folder. Without a project name, it uses the project that contains the current folder. The start hooks find the task from that folder and load `RULES.md`, `project-rules.md`, the knowledge indexes and `TASK.md`.
2. After each turn, hooks save the session history and record the session in `sessions.json`.
3. `task-update` reads the prompts and replies that are newer than each session's `processed_until`. The time moves forward only after the entries are written, so a failure can repeat events but cannot skip them. There is one time per session, because sessions can run at the same time. A session saves only its own messages. If two agents save the same session, the second one writes nothing.
4. `guard_hook.py` blocks file edits in main clones under `~/repos`, and in worktrees too for a session with `--no-code`. It checks edit tools fully and only common forms of shell commands.

## Saving without the user

1. The agent of a session saves its state when a piece of work is finished. `p end` and `p replace` ask it to do this first, and do not end a session while something is not saved.
2. If a session ends without saving, the SessionEnd hook starts `task.py save` in the background. After a crash, the start hook of the next session does this, and tells the agent to run `task.py save <session>` before it acts on the first message. This command waits for the save that runs, and prints the new entries.
3. The background agent (`lib/background.py`) gets the rules, `TASK.md` and the messages as text, and returns JSON. It has no tools, so text in the messages cannot make it do something. The script checks the answer and writes it. If the first agent in `[background]` fails, for example at its usage limit, the next one works.
4. A message that the user did not write starts with `[from CoS]` or `[from script]`. A decision that comes from such messages is saved as "By CoS", and it can never replace a decision of the user.

## Managing sessions

`lib/manage.py` has `p status`, `p end`, `p replace` and `p ask`.

1. A session is ended only if its agent is idle, its input field is empty, and its state is saved. Only a terminal that `p` or the page opened is closed. `p replace` starts the new session in the same terminal, so the user's view stays.
2. The size of the context comes from the status line in Claude Code, and from the session log in Codex. Without a known size, `p status` shows "context unknown".
3. `p task --tab` puts the first message in a file, because a terminal cuts a long command. It refuses a second session that may change code in the same task.
4. `p ask` gives a background agent the list of all tasks. The agent can only read: Claude Code allows it a few reading commands, and Codex runs it in its read-only sandbox.

## The CoS

The CoS (chief of staff) is the agent that the user always talks to. `cos.md` is its job. It gives work to task agents and does no other work, so its context stays small. Its memory is the overview of all tasks, its own `TASK.md`, and `p ask`.

1. `p cos` opens it, or moves the view to it. It must run in a Herdr terminal. It has `--no-code`, so the edit guard blocks code changes.
2. `bin/watch.py` watches the agents and uses no model. `p cos` and the start hooks start it, and only one runs. It reads the agents' own logs, because the session history has a turn only after its end.
3. It reports to the CoS only the result of a turn that the CoS or a script started. If the user wrote the newest message, the user has already seen the answer. Reports wait while the CoS works or its input field has text.
4. A talk of the user with a task agent lasts until one hour after the last message of the user. During this time, `p send`, `p replace` and `p end` refuse when an agent runs them without `--user-agreed`. The script asks the user before it replaces the session.
5. When `max_agents` task agents work, `p task --tab` and `p send` of an agent put the work in `watch/queue.json`. The work of one task keeps its order. A session that the user opens never waits.
6. At `replace_at` percent of the context, an idle session is replaced. If the user led that session, the new one tells the state and waits. Otherwise it continues with the next step. The CoS is also replaced above `cos_quiet_at` after a quiet hour.
7. If the last answer of a session is only the message of a usage limit, the work continues in the other tool. If the CoS stopped without a normal end, it is started again, at most 3 times in an hour.

## The page

The page is a thin layer on the terminals of Herdr. The agents run in Herdr as before, and the page does not change how the terminal works. `lib/herdr.py` is the only file that knows Herdr.

1. The list shows projects, tasks and the sessions that run, sorted by their start time, the newest first. An ended session is not in the list, but the address of its responses still opens for 30 days. The CoS is always the first entry, and the page follows it when its session is replaced. A red dot marks a session that waits for an answer, or that has an unread response to a message of the user. An answer to the CoS gets no dot, because the CoS reports it. A response is read when the user opens it on the page, or sends the next message in that session.
2. A message of the CoS or a script is folded and has another look. A task in backticks, such as `project/task`, becomes a link to its session.
3. The chat comes from the session history, so there is no second copy of the responses. The history is saved when a turn ends, so the chat does not show a response while the agent still writes it.
4. `page_hook.py` runs when a session starts and after each turn. It writes the terminal of the session to `cards/terminals.json`. An agent without this hook, such as pi, shows only its terminal screen. A session that an agent starts itself does not take the terminal.
5. The page reads only the visible part of a terminal. Reading more moves the user's own view of the terminal.
6. Before it sends a message, the page checks the input field of the terminal. If the field has text, or a menu is open, it asks the user first. It knows only fields that start with `❯` or `›`.
7. Before it sends a number, Enter, Space or Tab, the page checks that the question on the screen is still the one that the user saw. Otherwise it sends nothing.
8. The user can comment on several selected parts of the responses. The browser keeps the comments until they are sent. They go to the agent as one message, each one under its quoted text.
9. The "+" next to a task starts an agent in it. The server runs `p task <project> <task> --agent <name>` in a new Herdr tab, so the page and the terminal use the same command. The tab opens in the workspace where a session of the project runs, or in the workspace with the project's name. The user's own view does not change. The page can start only the agents in `config.toml` and `config.local.toml`.
10. `page_hook.py` also adds a page for a Markdown file that the agent created, and for a changed Markdown file that the reply names. It leaves out hidden folders. The Files page has the same structure as the list of sessions. It also shows `TASK.md`, `RULES.md` and the Markdown files and pictures in `outputs/` of every task, without an entry in its index. A file belongs to the task of its folder or worktree, otherwise to the task of the session that wrote it. The page shows the file itself, and the last changed file is first. The index keeps the 100 newest files. For a long reply or a new file, the terminal shows one line with the address.
11. `web/server.py` listens only on 127.0.0.1. It accepts only the addresses `127.0.0.1` and `localhost`, and only with the key in `cards/token`, because the page can control the agents. `page.py open` gives the browser this key.
12. Another device can open the page only if `config.local.toml` has a `tailscale_login`. The request must then come through `tailscale serve` in HTTP mode, which adds the header `Tailscale-User-Login` and removes a copy that the sender wrote. The server accepts a request with this login and one of the names in `cards/hosts`. The key is not used for these names. Tailscale adds the login also to a request that another website sends from the user's phone. So the server also requires the header `X-Page`, which a browser does not let another website send, and it refuses an `Origin` that is not its own address. Limit: with this setting, any program on this computer can write the login header itself and open the page without the key.
13. The server runs until the computer restarts or `page.py stop`. The hooks start it again.
14. HTML in Markdown is shown as text. A picture in a Markdown file is shown if it is a file on this computer; the page loads nothing from other websites. The libraries in `web/vendor/` are copies, so the page needs no network.

## Shared and private settings

1. This repository is public and has the shared settings. `config.local.toml` and `rules.local.md` have the values and rules of one machine, and Git ignores both.
2. The start hook loads `rules.local.md`, because Codex cannot include a second file in `AGENTS.md`. Agents that a session starts itself (subagents) do not get this text.
3. `~/.claude/settings.json` is a normal file. With a link, Claude Code would write its own changes into this repository. `settings.py` keeps a copy of what it installed in `claude-settings.json` in the data folder. With this copy, it can separate a change on this machine from a change in an update. If both changed the same value, the machine keeps its own value, and `install.sh` says so.
4. `githooks/pre-push` checks everything that a push sends for the first time, so it also finds a key that a later commit removed. It prints the place and never the data. An error in the check stops the push. `git push --no-verify` skips the check.

## Limits to know

1. Claude Code cuts off hook text above about 10,000 characters per hook (tested with 2.1.357). There are therefore two start hooks, each with a limit of 9,500 characters. A longer `TASK.md` is reduced to the goal, valid decisions and newest states.
2. Codex keeps 2,500 tokens of hook text by default, so `codex/hooks.json` sets `additionalContextLimit`.
3. Every hook command ends with `|| true`. Python exits with 2 when a script is missing, and both agents treat 2 as "block".
4. The agent chooses what is important, so `task-update` can leave something out. The session history still has it.
5. Herdr can report an open dialog as idle. `p end` also reads the input field, so it does not type into a dialog that starts its lines with `❯` or `›`.
6. The script sees a terminal every few seconds. If the user writes to an agent within that time after a turn of the CoS ended, that turn is not reported.
7. The usage limit is found by the words of the message that the agent shows. If a tool changes these words, the work stops, and the user must replace the session.
8. In Codex, the sandbox blocks the connection to Herdr. A CoS in Codex asks before each `p` command, until the user allows `p` always.
9. Codex opens a list when a message starts with `$`, and Enter then only chooses from the list. So scripts send Codex a plain sentence and no `$task-update`.
