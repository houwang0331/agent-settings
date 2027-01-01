# Task context design

A new session must continue a task without the user explaining it again, in both Claude Code and Codex.

## Files

```text
~/repos/agent-settings/          public; source of the system
~/projects/<half year>/<project>/   private git repository, no remote; for example 2026H2/anki-make
  AGENTS.md                      goal, code repositories, decisions and rules for the project (CLAUDE.md links to it)
  log.md                         decisions and rules that left AGENTS.md; made when the first one leaves
  mem/                           knowledge and procedures for this project
  tasks/<task>/
    TASK.md                      goal, Decisions (D), Result (F), Open (O), Careful (C)
    RULES.md                     rules in the user's words
    log.md                       lines that left TASK.md and RULES.md, with the reason; no session loads it
    sessions.json                tool, start, end and processed_until of each session
    worktrees.txt                the task's worktrees
    outputs/                     files worth keeping; not committed
    mem/                         knowledge (K_<name>.md) and procedures (S_<name>.md)
~/projects/cos/                  the CoS: a project and a task in one folder, with the same files as a task
~/data/agentic-code/
  mem/                           knowledge and procedures for all projects
  session-history/               every session; see session-history/DESIGN.md
  context/                       how full the context of each Claude Code session is, written by the status line
  saving/                        one lock for each task, so that only one background save runs
  watch/                         work that waits, the state and the log of the script that watches the agents
  claude-settings.json           what the last install wrote to ~/.claude/settings.json
  web/                           the data of the page: its key, the HTML pages for the user (`pages/`), which responses are read, and the images that the user sent
~/wt/<repo>/<project>-<task>/    the task's code
```

Projects and repositories go into the folder of the half year when they started, and never move. One that is used all the time, such as `agent-settings`, stays directly in `~/projects` or `~/repos`. Each name is used once, so commands need only the name. `tasklib.projects()` and `tasklib.tasks()` are the only code that knows these folders.

Lists show a project for 100 days and a task for 30 days after the last use. There is no "finished" status that someone must maintain, and nothing is deleted. `p status --all` shows everything, and `p ask` always searches everything.

## How it works

1. `p task` opens the agent in the task folder. Without a project name, it uses the project that contains the current folder. The start hooks find the task from that folder and load `RULES.md`, `project-rules.md`, the titles of the files in the two shared `mem/` folders, and `TASK.md`.
2. An agent can also use the data folder, the project and the worktrees of its task. In Claude Code, the data folder is in the shared settings, and `p task` passes the others with `--settings`. With `--add-dir`, Claude Code asks about each new folder in each session. No session gets all of `~/repos` or `~/wt`. Claude Code loads skills, commands and subagents in `.claude/` of an extra folder only with `--add-dir`, so `p task` uses it for a folder that has them, and the user trusts that repository once. Codex gets the folders with `--add-dir`.
3. After each turn, hooks save the session history and record the session in `sessions.json`.
4. `task-update` reads the prompts and replies that are newer than each session's `processed_until`. The time moves forward only after the changes are written, so a failure can repeat events but cannot skip them. There is one time per session, because sessions can run at the same time. A session saves only its own messages. If two agents save the same session, the second one writes nothing.
5. `guard_hook.py` blocks file edits in main clones under `~/repos`, and in worktrees too for a session with `--no-code`. It checks edit tools fully and only common forms of shell commands.
6. Only a task of the project `agent-settings` may change the repository `agent-settings`, and the same is true for `tool-settings` (`tasklib.OWN_PROJECT`). `worktree.py` creates no worktree for a task of another project, so the agent stops before it does any work. `guard_hook.py` also blocks the edits, in the main clone and in every worktree. Both messages name the correct project. A task that already has a worktree of the repository in its `worktrees.txt` may finish its work there. A session outside every project is not blocked.

## The memory of a task

1. `lib/taskfile.py` is the only code that knows the form of `TASK.md`. An agent sends changes (`add`, `remove`, `change`), and the script makes them. A line that nobody names stays, so a forgotten line is not lost, and parallel sessions do not remove each other's lines. Only lines in Open can change their text.
2. A line that leaves needs a reason and moves to `log.md`. An ID is never used again. `p ask` searches `log.md`.
3. `task.py add` and `task.py remove` make one change at once, for a finding during the work. They do not move `processed_until`, so the session still counts as not saved. They refuse decisions, because only `apply` can check who made one.
4. `apply` refuses a save if a Markdown file in `outputs/` or `mem/` is not named in `TASK.md`, or if a new F line names a Markdown file that does not exist.
5. A decision leaves only when a new one replaces it. If the new one came through the CoS, the script requires the words of the user and saves them in the line. It does not check that they are real.
6. The user moves a `K_` or `S_` file by hand or asks an agent. There is no index: the start hook reads the first line of each file. The next save corrects the path in `TASK.md` and commits both folders.
7. A decision for the whole project goes to "Decisions" in the project's `AGENTS.md`, only after the user agreed. Replaced and removed lines of `AGENTS.md` move to `log.md` of the project.
8. Before 2026-12-29, `TASK.md` was a list of decisions and states, and `candidates.md` had possible knowledge. The first change of such a task gives it the new form (`taskfile.upgrade()`): the complete old text goes to `log.md`, the valid decisions stay, the newest state becomes O1, and the candidates go to Careful. `task.py convert` does the same and makes better changes at once.

## Saving without the user

1. The agent of a session saves its state when a piece of work is finished. `p end` and `p replace` ask it to do this first, and do not end a session while something is not saved.
2. If a session ends without saving, the SessionEnd hook starts `task.py save` in the background. After a crash, the start hook of the next session does this, and tells the agent to run `task.py save <session>` before it acts on the first message. This command waits for the save that runs, and prints the new `TASK.md`.
3. The background agent (`lib/background.py`) gets the rules, `TASK.md`, the messages and the final reports of Claude Code subagents as text, and returns JSON. It can return the text of a new `K_` or `S_` file, and the script writes it only into `mem/` of the task. It has no tools, so text in the messages cannot make it do something. The script checks the answer and writes it. If the first agent in `[background]` fails, for example at its usage limit, the next one works.
4. A message that the user did not write starts with `[from CoS]` or `[from script]`. Claude Code can put marks around a long message; `tasklib.sender()` knows them. If there is more text around the marks, the user pasted the block, and the message counts as the user's. A decision that comes from such messages is saved as "By CoS", and it replaces another decision only with the words of the user.

## Managing sessions

`lib/manage.py` has `p status`, `p end`, `p replace` and `p ask`.

1. A session is ended only if its agent is idle, its input field is empty, and its state is saved. Only a terminal that `p` or the page opened is closed. `p replace` starts the new session in the same terminal, so the user's view stays.
2. The size of the context comes from the status line in Claude Code, and from the session log in Codex. Without a known size, `p status` shows "context unknown".
3. `p task --tab` puts the first message in a file, because a terminal cuts a long command. It refuses a second session that may change code in the same task.
4. `p ask` gives a background agent the list of all tasks. The agent can only read: Claude Code allows it a few reading commands, and Codex runs it in its read-only sandbox.

## The CoS

The CoS (chief of staff) is the agent that the user always talks to. `cos.md` is its job. It gives work to task agents and does no other work, so its context stays small. Its memory is the overview of all tasks, its own `TASK.md`, and `p ask`.

1. `p cos` opens it, or moves the view to it. It must run in a Herdr terminal. It has `--no-code`, so the edit guard blocks code changes. Only one runs: `p cos` writes its process ID to `watch/cos.json` under a lock and then becomes the agent. This entry counts only while the process exists, so a CoS that stopped or crashed does not block a new one. If someone starts an agent in the folder by hand while a CoS runs, the start hook warns in that session.
2. `bin/watch.py` watches the agents and uses no model. `p cos` and the start hooks start it, and only one runs. It reads the agents' own logs, because the session history has a turn only after its end.
3. The CoS gets no message about the work of agents, and it does not pass on their answers. The user reads each answer in the session of the agent. A red dot on the page shows the sessions that need the user, no matter who gave the work.
4. `sessionlib.needs()` decides about the dot, and `p status` shows its words:
   1. "waits for your reply": the agent does not work. An open session has only two states: the agent works, or it is the user's turn. So the dot reminds the user of every open session, and it goes away when the agent gets its next message, or when the session is ended or replaced. Reading an answer does not remove it. The CoS follows the same rule.
   2. "waits for you": the agent asks a question.
   3. "not started": an agent that the script, the page or `p task --tab` opened has no session or did not receive its first message after one minute, for example because it asks if the user trusts a folder. `web/starts.json` has these agents. The script sends nothing to them, because Enter would answer the question. An agent without a first message counts as started when it has a session. In Codex, such an agent is never shown as "not started", because its session can be unknown. Work that no agent could get is also shown, with the reason.
   4. "usage limit": the last answer is only the message of a usage limit, and the work did not continue in the other tool.
   5. "stopped": the agent stopped without a normal end. `bin/watch.py` writes it to `web/stopped.json`. It stays in the list, although other ended sessions leave it, until the user ends or replaces it, a new session of the task starts, or the same session runs again.
5. A talk of the user with a task agent lasts until one hour after the last message of the user. During this time, `p send`, `p replace` and `p end` refuse when an agent runs them without `--user-agreed`. The script asks the user before it replaces the session.
6. When `max_agents` task agents work, `p task --tab` and `p send` of an agent put the work in `watch/queue.json`. The work of one task keeps its order. A session that the user opens never waits.
7. At `replace_at` percent of the context, an idle session is replaced. If the user led that session, the new one tells the state and waits. Otherwise it continues with the next step. The CoS is also replaced above `cos_quiet_at` after a quiet hour.
8. If the last answer of a session is only the message of a usage limit, the work continues in the other tool. If the CoS stopped without a normal end, it is started again, at most 3 times in an hour.

## The page

The page is a thin layer on the terminals of Herdr. The agents run in Herdr as before, and the page does not change how the terminal works. `lib/herdr.py` is the only file that knows Herdr.

1. The list shows projects, tasks and the sessions that run, sorted by their start time, the newest first. An ended session is not in the list, but the address of its responses still opens for 30 days. An agent that stopped without a normal end stays in the list. The CoS is always the first entry, and the page follows it when its session is replaced. A red dot marks a session that needs the user; "The CoS" above lists the cases. "End" and "Replace" at the bottom of a task session save its state in `TASK.md` and then end it, or continue in a new session with the same agent. "End" does not ask first. "Replace" asks once, and so do both buttons for work that no agent got, because "End" then deletes this work. The buttons run `p end` or `p replace`, and also work for a session that stopped. If the agent works or asks a question, Esc stops it first. The agent saves its own state; if it is gone or does not save, a background agent does it, and if that fails, nothing is ended and the page shows the reason. A lock (`web/ending.lock`) prevents that two programs or two taps end or replace the same session. The CoS has no such buttons, because the script replaces it when needed.
2. A message of the CoS or a script is folded and has another look. A task in backticks, such as `project/task`, becomes a link to its session.
3. The chat comes from the session history, so there is no second copy of the responses. The history is saved when a turn ends, so the chat does not show a response while the agent still writes it. A message to the agent is there at once, on every device:
   1. The server adds the messages from the agent's own log that the history does not have yet, also those that the user typed in the terminal. The same message has the same time in both, so it is shown once.
   2. An agent that works logs a new message only when it reads it. Until then, the server keeps a message from the page in its memory, and the chat shows it with "Sent". It finds the message in the log by its text and time. If the agent does not work and the log does not have the message after 10 seconds, for example a command, it is not shown any more. Limit: a message that the user types in the terminal while the agent works is shown when the agent reads it.
   3. A phone stops a page in the background, and its open request can then stay without an answer. So the page asks again when it becomes visible.
4. `page_hook.py` runs when a session starts and after each turn. It writes the terminal of the session to `web/terminals.json`. An agent without this hook, such as pi, shows only its terminal screen. A session that an agent starts itself does not take the terminal. For Codex, `lib/codexlib.py` finds the terminal; see "Limits to know".
5. The page reads only the visible part of a terminal. Reading more moves the user's own view of the terminal.
6. Before it sends a message, the page checks the input field of the terminal. If the field has text, or a menu is open, it asks the user first. It knows only fields that start with `❯` or `›`.
7. Before it sends a number, Enter, Space or Tab, the page checks that the question on the screen is still the one that the user saw. Otherwise it sends nothing.
8. The user can add images to a message with "Image" or by pasting. The browser makes each one at most 2000 pixels wide and high, which also removes the place where a photo was taken. The server saves it in `~/data/agentic-code/web/images`, and the message gets a line with its path, because a terminal takes only text. The agent opens the file itself, and the chat shows the image. The server deletes images after 1 day: it checks when it starts, every 30 minutes, and before it saves a new one.
9. The user can comment on several selected parts of the responses. The browser keeps the comments until they are sent. They go to the agent as one message, each one under its quoted text.
10. If the last response ends with a numbered list whose last item is "Chat about it", the page shows the other answers as buttons in the place of the list. A tap sends the number and the text of the answer, and then the comments, words and images that the user already added. The message field is the last answer. The buttons become a list again when the user replied or the agent works.
11. The "+" next to a task starts an agent in it. The server runs `p task <project> <task> --agent <name>` in a new Herdr tab, so the page and the terminal use the same command. The tab opens in the workspace where a session of the project runs, or in the workspace with the project's name. The user's own view does not change. The page can start only the agents in `config.toml` and `config.local.toml`. The "−" next to a task removes it from the list on every device. It is there only if no session of the task runs or needs the user, and the server checks this again. `web/removed.json` has the removed tasks. Only the list of sessions leaves them out: the files, `p status` and `p ask` still have them. A task comes back when a session of it starts or runs again. The start hook sees this, and `bin/watch.py` sees it for an agent without hooks. A change of `TASK.md` does not bring it back. A project without a task or session in this list is not in the list either.
12. The Pages tab shows the HTML files in `~/data/agentic-code/web/pages`. Agents write them with the skill `page`, only when the user asks. The files are the only record: there is no index, and a file that the user copies into the folder is also a page. The list is sorted by the time when a page was made, which is in the name of the file; a change does not move a page. The search finds pages with all words in the title or the text. "Delete" in the line of a page asks once and then removes the file permanently. Markdown files, `TASK.md`, `RULES.md` and `outputs/` are not shown. For a long reply, the terminal shows one line with the address of its session.
13. `web/server.py` listens only on 127.0.0.1. It accepts only the addresses `127.0.0.1` and `localhost`, and only with the key in `web/token`, because the page can control the agents. `page.py open` gives the browser this key.
14. Another device can open the page only if `config.local.toml` has a `tailscale_login`. The request must then come through `tailscale serve` in HTTP mode, which adds the header `Tailscale-User-Login` and removes a copy that the sender wrote. The server accepts a request with this login and one of the names in `web/hosts`. The key is not used for these names. Tailscale adds the login also to a request that another website sends from the user's phone. So the server also requires the header `X-Page`, which a browser does not let another website send, and it refuses an `Origin` that is not its own address. Limit: with this setting, any program on this computer can write the login header itself and open the page without the key.
15. The server runs until the computer restarts or `page.py stop`. The hooks start it again.
16. HTML in Markdown is shown as text, and the page loads nothing from other websites. The libraries in `web/vendor/` are copies, so the page needs no network.
17. An HTML page must not reach the key or the server. No address gives its HTML; `pages.js` gets it as data, with the same checks as all data, and shows it in a frame. The frame has `sandbox` without `allow-scripts`, so no script runs, and its own Content Security Policy, which allows only styles and pictures that are in the file. `page.py add` also refuses scripts and everything that loads something, so that the author sees the problem. This check is for good pages and is not the protection. The frame has `allow-same-origin`, because the tab reads the selected text. So `allow-scripts` must never be added: both together would give a page the key. The Pages tab allows styles in HTML (`'unsafe-inline'`), because the frame takes over the rules of the tab; the Sessions tab does not.
18. The user can chat about a page or a selected text. The chat is below the page and closed until the user presses "Chat", or selects text and presses "Chat about this text". "Close" keeps the conversation. The server starts a short agent with `background.py`, as `p ask` does, with the content of the page. The browser keeps the conversation and sends it with each question; nothing is saved, and it ends when the user leaves the page. The agent can only read `~/projects` and the data folder. To change the page, it returns old and new text. The server puts them into this page only if each old text occurs exactly once and the result passes the check of `page.py add`. One earlier version stays in `pages/.before/` for "Undo last change". If the user leaves before the answer, the page is not changed.
19. Safari reports no events from a frame without scripts, so the tab looks at the selection four times each second.
20. "Changes" shows the code that the agent changed, for a session whose task has a worktree that exists, also after the session ended. It is not for the phone: the button is hidden at the width of the narrow layout. `lib/difflib_page.py` runs Git, and `web/changes.js` draws the lines, with highlight.js for the colors. "All changes" goes from the common commit with `origin/main` or `origin/master` to the files on disk. The server does not fetch, so this commit can be old. "Uncommitted" goes from the last commit. Both include files that Git does not track yet.
21. While the view is open, `/api/watch` has a part "diff": the list of files with their counts and a hash, but no code. The server looks at most once per second, and after a long check it waits 20 times as long as the check took, at most 5 seconds. The page then asks for the lines of the files whose hash changed (`/api/diff/file`). Unchanged lines come from the base commit when the user opens them (`/api/diff/lines`). A file with more than 1,000 changed lines starts closed, and all files do if the changes are larger than 2 MB.
22. When a file changes, the page keeps the file that the user reads in its place, or the comment that the user writes (`keep()` in `web/changes.js`). The comment field is never taken out of the page while its file changes, and nothing changes while a character is composed, for example a Chinese one. A comment looks for the text of its lines again. If the text is gone, the comment moves to the top of the file and shows the old text.
23. The comments of "Changes" stay in the browser under the name of the task, so a replaced session does not lose them. "Send" sends the comments of the open view, with the file, the line numbers and the text of each line.
24. The browser names the project, the task and the line in `worktrees.txt`, never a folder. It gets a file only if the file is in the current list of changes. A link shows only its target, as in Git. Git runs without the diff programs that a repository can set. `--no-optional-locks` is not enough to protect the index of the agent, because `git diff` still writes it, so `diff.autoRefreshIndex` is off. Limit: Git still runs a `clean` filter from its own configuration, such as Git LFS, for a changed file that uses it.
25. In a response, the page gives the four key words of a report ("Changed", "Tested", "Not tested", "You decide") a color and starts each on a new line (`markReport()` in `web/app.js`), because agents do not always write them on separate lines. The word must be bold, have a colon, and be at the start of a part: at the start of a paragraph or list item, after a line break, or after the end of a sentence. Limit: in the middle of a paragraph, a key word without a full stop before it stays as it is.

## Shared and private settings

1. This repository is public and has the shared settings. `config.local.toml` and `rules.local.md` have the values and rules of one machine, and Git ignores both.
2. The start hook loads `rules.local.md`, because Codex cannot include a second file in `AGENTS.md`. Agents that a session starts itself (subagents) do not get this text.
3. `~/.claude/settings.json` is a normal file. With a link, Claude Code would write its own changes into this repository. `settings.py` keeps a copy of what it installed in `claude-settings.json` in the data folder. With this copy, it can separate a change on this machine from a change in an update. If both changed the same value, the machine keeps its own value, and `install.sh` says so.
4. `githooks/pre-push` checks everything that a push sends for the first time, so it also finds a key that a later commit removed. It prints the place and never the data. An error in the check stops the push. `git push --no-verify` skips the check.
5. `install.sh` links each skill separately. A link to the whole folder would hide the skills that the machine already has. It moves an existing skill only if its folder has the same name, and puts it into `skills-backup` next to the skills folder. Claude Code and Codex load every folder with a `SKILL.md` in the skills folder, also `page.bak-<time>` (tested with Claude Code 2.1.352 and Codex 0.180.0). If the skills folder is the one of this repository, `install.sh` removes only the link to it and never renames anything in it.
6. `~/.codex/config.toml` belongs to Codex and the user, so `codex_statusline.py` only adds text to it. It adds the server of `codex/statusline.py`, and selects it if the file has no `status_line` and no `status_line_provider`. If the server is already there, it changes nothing, so a user who chose another status line keeps it. Before it writes, it compares all values before and after. If another value would change, or the file is not valid, it writes nothing and prints the lines to add by hand.

## Limits to know

1. Claude Code cuts off hook text above about 10,000 characters per hook (tested with 2.1.357). There are therefore two start hooks, each with a limit of 9,500 characters. If `TASK.md` does not fit, the hook tells the agent to read the complete file first.
2. Codex keeps 2,500 tokens of hook text by default, so `codex/hooks.json` sets `additionalContextLimit`.
3. Every hook command ends with `|| true`. Python exits with 2 when a script is missing, and both agents treat 2 as "block".
4. The agent chooses what is important, so `task-update` can leave something out. The session history still has it. If agents do not remove old lines, `TASK.md` grows and has lines that are not true any more.
5. Herdr can report an open dialog as idle. `p end` also reads the input field, so it does not type into a dialog that starts its lines with `❯` or `›`.
6. If the CoS sends new work before the user replied to an answer, the dot goes away until the next answer. Both answers are then in the chat. A sentence at the end of the message tells the agent to ask an open question again (`cos.send()`). It is not added to text of the user, to the save command, or to the question of the script about a full context.
7. If the script replaces a full session before the user replied to its last answer, that answer leaves the list with the old session. The new session tells the state or continues, and its answer gets a dot.
8. If the user sends only a pasted message of the CoS and no own words, it counts as a message of the CoS.
9. The usage limit is found by the words of the message that the agent shows. If a tool changes these words, the work stops, and the user must replace the session.
10. In Codex, the sandbox blocks the connection to Herdr. A CoS in Codex asks before each `p` command, until the user allows `p` always.
11. Codex opens a list when a message starts with `$`, and Enter then only chooses from the list. So scripts send Codex a plain sentence and no `$task-update`.
12. The background agent does not get the reports of Codex subagents. Reports that arrive after the last save, without a new message of the user, do not count as unsaved work.
13. A page can have text that gives orders to the agent that answers questions about it. The worst result is a wrong answer or a wrong change of this page, because this agent cannot write files, and a page cannot send data.
14. `codex` without `-c` or `--no-daemon` runs its sessions in one process for all terminals, `codex app-server` (tested with Codex 0.180.0). This process runs the hooks, and it keeps the variables of the terminal that started it first. So `HERDR_PANE_ID` and `AGENTIC_NO_CODE` can belong to another session. Each hook therefore first calls `own_environment()` in `lib/codexlib.py`. It asks the shared process for the tool server `codex_tui` of the session. Only the Codex program in the terminal of the session listens on the port of this server, so the hook reads the variables of that program. This takes about 70 ms. If there is no answer, the variables are removed, because no terminal is better than the wrong one, and an error goes to `hook-errors.log`. Limit: the name `codex_tui` is not documented, so a new version of Codex can change it. Then the page shows only the terminal screen of these sessions.
15. `p` starts Codex with `--no-daemon`, so `--no-code` does not depend on this search, and `p` commands of the agent see the correct terminal. A session that the user starts with `codex` still uses the shared process. In its shell, `HERDR_PANE_ID` can be wrong, but `CODEX_THREAD_ID` is correct, so `S.own_pane()` uses that first.
