"""What `p status`, `p end`, `p replace` and `p ask` do. Standard library only."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import background as B
import herdr as H
import sessionlib as S
import taskfile as F
import tasklib as T
import weblib as C

# name on the page -> (name in config.toml, message that saves the state, command that ends the agent)
SAVE = "[from script] Save the state of this session now. Use the task-update skill, and do nothing else."
TOOLS = {"Claude Code": ("claude", "/task-update", "/exit"),
         # Codex opens a list for "$task-update", and Enter then only chooses from the list.
         "Codex": ("codex", SAVE, "/quit")}
POLL = float(os.environ.get("AGENTIC_POLL_SECONDS", "2"))
CONTINUE = ("[from script] Continue this task. Open in TASK.md has the next steps in order; \"Not tested\" there is a known gap "
            "and not a step. If nothing is left to do, or if the next step needs a decision of the user, say so and do nothing.")
SAVE_SECONDS, QUIT_SECONDS = 180, 20
STOP_SECONDS = float(os.environ.get("AGENTIC_STOP_SECONDS", "5"))  # after Esc
QUIET_SECONDS = float(os.environ.get("AGENTIC_QUIET_SECONDS", "15"))  # an agent that is idle so long after /task-update does not save


class Refused(Exception):
    """The text is for the user."""


# --------------------------------------------------------------------------- the overview


def context(session: str, agent: str) -> tuple[int, int]:
    """(tokens in the context, size of the context). 0 if unknown."""
    if agent == "Claude Code":  # written by statusline.py
        d = json.loads(T.read(T.DATA / "context" / f"{session}.json") or "{}")
        return d.get("used", 0), d.get("size", 0)
    for f in (T.HOME / ".codex" / "sessions").glob(f"*/*/*/rollout-*-{session}.jsonl"):
        for line in reversed(T.read(f).splitlines()):
            if '"token_count"' in line:
                info = (json.loads(line).get("payload") or {}).get("info") or {}
                used = info.get("last_token_usage") or {}
                return used.get("input_tokens", 0), info.get("model_context_window") or 0
    return 0, 0


def percent(s: dict) -> int | None:
    used, size = context(s["session"], s["agent"]) if s["session"] else (0, 0)
    return round(used * 100 / size) if size else None


def project_goal(project: Path) -> str:
    m = re.search(r"^## Goal\n(.*?)(?=^#|\Z)", T.read(project / "AGENTS.md"), re.S | re.M)
    return T.one_line(m[1]) if m else ""


def task_line(task: Path, room=140) -> str:
    """What is open in a task, or its goal if it has no saved work"""
    text = T.read(task / "TASK.md")
    items = [F.text_of(x) for x in F.lines(text, "O") or F.lines(text, "S")[-1:]]  # S: the newest state in the old form
    if items:
        line = f"Open ({len(items)}): {'; '.join(items)}"
    else:
        line = "Nothing is open" if F.lines(text) else f"Goal: {T.one_line(T.goal_of(text))}"
    return line if len(line) <= room else line[:room - 1] + "…"


def status(everything=False) -> str:
    import cos as K
    listing, out = S.listing(), []
    limit = T.limit("replace_at")
    live = [s for s in listing["sessions"] if s["pane"] or s["needs"]]
    folders, all_tasks = T.projects(), T.tasks()
    names, recent = (list(folders), list(all_tasks)) if everything else T.shown({(s["project"], s["task"]) for s in live})
    rows = [(n, key) for n in names if n != T.COS for key in [None, *(k for k in recent if k[0] == n)]]
    for name, key in rows:
        project = folders[name]
        if not key:
            out += ["" if out else None, f"{name}: {project_goal(project) or T.GOAL_UNSET}"]
            continue
        task = all_tasks[key]
        out.append(f"  {task.name}: {task_line(task)}")
        missed = T.missed_sessions(task)
        records = T.load_sessions(task)
        for s in live:
            if (s["project"], s["task"]) == (project.name, task.name):
                if s["note"]:
                    out.append(f"    {s['needs']}. {T.one_line(s['note'])[:400]}")
                    continue
                if S.not_started(s):
                    out.append(f"    {s['pane']} | {s['agent']} | {s['needs'] or 'starts now'}")
                    continue
                used = percent(s)
                out.append("    " + " | ".join(filter(None, [
                    s["session"][:8] or s["pane"] or s["id"][:8], s["agent"], s["needs"] or S_NAMES.get(s["status"], s["status"]),
                    f"context {used}%{' (replace it)' if used >= limit else ''}" if used is not None else "context unknown",
                    "not saved" if s["session"] in missed or not s["session"] else "saved",
                    "may not change code" if records.get(s["session"], {}).get("no_code") else ""])))
        ended = [m[:8] for m in missed if m not in {s["session"] for s in live}]
        if ended:
            out.append(f"    not saved, and in no known terminal: {', '.join(ended)}")
    hidden = len(all_tasks) - len(recent)
    waiting = K.overview()
    if waiting:
        out.append(f"\nWork that waits, because {limit_text()} work or the agent is busy:\n{waiting}")
    if hidden:
        out.append(f"\n{hidden} older task(s) are not shown: p status --all")
    if listing["problem"]:
        out.append(f"\nThe running sessions are not shown: {listing['problem']}")
    return "\n".join(x for x in out if x is not None)


def limit_text() -> str:
    return f"{T.limit('max_agents')} agents"


S_NAMES = {"blocked": "waits for you", "done": "idle"}


# --------------------------------------------------------------------------- ending and replacing a session


def find(words: list[str], project: str, stopped=False) -> dict:
    """The running session with this ID, or the only one of this task. `stopped`: also one that stopped without a normal end."""
    live = [s for s in S.listing()["sessions"] if s["pane"] or (stopped and s["needs"])]
    if len(words) == 1:
        found = [s for s in live if words[0] == s["pane"] or (len(words[0]) >= 6 and s["id"].startswith(words[0]))]
        if len(found) == 1:
            return found[0]
        words = [T.COS if words[0] == T.COS else project, words[0]]
    found = [s for s in live if [s["project"], s["task"]] == words]
    if not found:
        raise Refused(f"No running session: {' '.join(w for w in words if w)}")
    if len(found) > 1:
        rows = "\n".join(f"  {name(s)}  {s['agent']}, {s['needs'] or S_NAMES.get(s['status'], s['status'])}: {s['title']}" for s in found)
        raise Refused(f"This task has {len(found)} open sessions, so nothing was ended. Give the ID of one:\n{rows}")
    return found[0]


def name(s: dict) -> str:
    """The short ID of a session for the user"""
    return s["session"][:8] or s["pane"] or s["id"][:8]


def now(s: dict) -> dict | None:
    """The session as it is at this moment, or None if its agent is gone"""
    return next((x for x in S.listing()["sessions"] if x["pane"] == s["pane"]), None)


def wait(s: dict, seconds: float, ready) -> bool:
    end = time.time() + seconds
    while not ready(now(s)):
        if time.time() > end:
            return False
        time.sleep(POLL)
    return True


def idle(s: dict | None) -> bool:
    if s and s["status"] == "blocked":
        raise Refused("The agent waits for an answer from the user, so the session was not ended.")
    return not s or s["status"] in ("idle", "done")


@contextmanager
def only_one(s: dict):
    """The session as it is now. A second try to end or replace it is refused, also from another program."""
    C.prepare()
    with open(C.DATA / "ending.lock", "a") as f:  # each session has its own byte in this file
        try:
            fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, int(hashlib.sha256(s["id"].encode()).hexdigest()[:7], 16))
        except OSError:
            raise Refused("This session is already being ended or replaced.") from None
        fresh = next((x for x in S.listing()["sessions"] if x["id"] == s["id"] and (x["pane"] or x["needs"])), None)
        if not fresh:
            raise Refused("This session is not open any more.")
        yield fresh


def interrupt(s: dict) -> None:
    """Stop the work of the agent, or cancel its question, with Esc. An agent that asks about trust ends then."""
    def settled(x: dict | None) -> bool:
        return not x or (x["status"] in ("idle", "done") and not S.not_started(x))
    for _ in range(4):  # an agent that did not start can start its work after the first Esc
        if settled(now(s)):
            return
        H.press(s["pane"], ["esc"])
        wait(s, STOP_SECONDS, settled)
    if not settled(now(s)):
        raise Refused("The agent did not stop, so the session was not ended. End it in its terminal.")


def save(s: dict, task: Path) -> None:
    """The agent of the session saves its own state. If it cannot, or if it is gone, a background agent does it."""
    sid = S.session_id(s)
    # The hook saves the history after a turn. It does not run after Esc, an error or a crash.
    r = subprocess.run([sys.executable, str(T.REPO / "session-history" / "save_sessions.py"), "all"], capture_output=True, text=True,
                       env={**os.environ, "SESSION_HISTORY_ROOT": str(T.HISTORY)})
    if r.returncode:
        raise Refused(f"The session history is not saved, so the session was not ended.\n{r.stderr.strip()[-600:]}")
    if sid not in T.missed_sessions(task):
        return
    if s["pane"]:
        H.send(s["pane"], TOOLS[s["agent"]][1])
        worked = time.time()

        def finished(x: dict | None) -> bool:
            nonlocal worked
            if not idle(x):
                worked = time.time()
                return False
            return sid not in T.missed_sessions(task) or time.time() - worked > QUIET_SECONDS
        try:
            wait(s, SAVE_SECONDS, finished)
        except Refused:
            raise Refused("The agent asks the user something while it saves its state, so the session was not ended.") from None
    if sid in T.missed_sessions(task):
        r = subprocess.run([sys.executable, str(T.REPO / "bin" / "task.py"), "--task", str(task), "save", sid], capture_output=True, text=True)
        if r.returncode or sid in T.missed_sessions(task):
            raise Refused(f"The state is not saved, so the session was not ended.\n{(r.stdout + r.stderr).strip()[-600:]}")


def finish(s: dict, seconds: float, agreed: bool, stop: bool, close: bool) -> None:
    if s["pane"] and s["pane"] == os.environ.get("HERDR_PANE_ID"):
        raise Refused("A session cannot end itself. Run this in another terminal.")
    import cos as K
    if s["pane"] and not agreed and K.user_talks(s):
        raise Refused("The user talks to this agent directly. Ask the user first, and then use --user-agreed.")
    if not s["note"]:  # with a note, it is only work that no agent got
        if s["agent"] not in TOOLS or not s["task"]:
            raise Refused("This session has no task, or its agent is not known, so its state cannot be saved. End it in its terminal.")
        task = T.tasks()[s["project"], s["task"]]
        if s["pane"]:
            if stop:
                interrupt(s)
            elif not wait(s, seconds, idle):
                raise Refused(f"The agent still works after {seconds:.0f} seconds, so the session was not ended.")
            s = now(s) or {**s, "pane": ""}  # Esc also ends an agent that asked about trust
        if s["pane"]:
            if not S.session_id(s):
                raise Refused("The session of this agent is not known, so its state cannot be checked. End it in its terminal.")
            left = S.unfinished(s["pane"])
            if left:
                raise Refused(f"The terminal shows text that is not sent, or an open menu, so the session was not ended: “{left[:200]}”")
        save(s, task)
        # The sandbox of Codex lets the agent write these files, but not commit them.
        T.commit(T.projects()[s["project"]], T.saved_files(T.projects()[s["project"]], task), f"Update task {task.name}")
        if s["pane"]:
            H.send(s["pane"], TOOLS[s["agent"]][2])
            if not wait(s, QUIT_SECONDS, lambda x: not x):
                raise Refused("The state is saved, but the agent did not end. End it in its terminal.")
            if close and s["pane"] in S.opened():
                H.close(s["pane"])
    S.change(S.STOPPED, lambda all_: {k: r for k, r in all_.items() if k != s["id"]})


def end(s: dict, seconds: float, agreed=True, stop=False) -> None:
    """Save the state of a session that runs or that stopped, and end it.

    `agreed`: the user knows about it, so a talk of the user with this agent does not stop it.
    `stop`: do not wait for the work or the question of the agent. Only the user decides this, on the page.
    """
    with only_one(s) as s:
        finish(s, seconds, agreed, stop, close=True)


def replace(s: dict, seconds: float, agent: str | None, message: str, agreed=True, stop=False) -> str:
    """The new session starts in the same terminal, so the user's view stays. For a stopped session, it starts in a new one."""
    with only_one(s) as s:
        task = T.tasks().get((s["project"], s["task"]))
        record = S.unreceived(s)
        no_code = bool(record.get("no_code") or task and T.load_sessions(task).get(S.session_id(s), {}).get("no_code"))
        import cos as K
        agent = agent or (TOOLS[s["agent"]][0] if s["agent"] in TOOLS else record.get("start") or K.choose_agent())
        message = message or record.get("work") or CONTINUE
        finish(s, seconds, agreed, stop, close=False)
        try:
            return S.start(s["project"], s["task"], agent, message, no_code, s["pane"])
        except H.Problem as e:
            if s["project"] == T.COS:
                raise
            S.not_given(s["project"], s["task"], message, str(e), agent, no_code)
            raise Refused(f"The session is saved and ended, but the new one did not start. The list shows it as \"not started\".\n{e}") from None


# --------------------------------------------------------------------------- asking the memory


def ask(question: str) -> str:
    index = []
    for task in T.tasks().values():
        ends = [r.get("end", "")[:10] for r in T.load_sessions(task).values()]
        index.append(f"{task.relative_to(T.PROJECTS)} | {max(ends, default='')} | goal: {T.one_line(T.goal_of(T.read(task / 'TASK.md')))} | {task_line(task, 200)}")
    rules = T.read(T.REPO / "lib" / "ask.md").format(projects=T.PROJECTS, history=T.HISTORY, mem=T.MEM)
    return B.run(f"{rules}\n# All tasks: folder, last use, goal, what is open\n" + "\n".join(index) + f"\n\n# Question\n{question}\n", read=True)
