"""What `p status`, `p end`, `p replace` and `p ask` do. Standard library only."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import background as B
import herdr as H
import sessionlib as S
import tasklib as T

# name on the page -> (name in config.toml, message that saves the state, command that ends the agent)
TOOLS = {"Claude Code": ("claude", "/task-update", "/exit"),
         # Codex opens a list for "$task-update", and Enter then only chooses from the list.
         "Codex": ("codex", "[from script] Save the state of this session now. Use the task-update skill, and do nothing else.", "/quit")}
POLL = float(os.environ.get("AGENTIC_POLL_SECONDS", "2"))
CONTINUE = "[from script] Continue this task. TASK.md has its newest state and the next step."
SAVE_SECONDS, QUIT_SECONDS = 180, 20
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
    """The newest state of a task, or its goal"""
    text = T.read(task / "TASK.md")
    states = [e["line"] for e in T.entries(text) if e["type"] == "S"]
    line = states[-1].removeprefix("- ") if states else f"Goal: {T.one_line(T.goal_of(text))}"
    return line if len(line) <= room else line[:room - 1] + "…"


def tasks() -> list[tuple[Path, Path]]:
    return [(T.PROJECTS / p, T.PROJECTS / p / "tasks" / t) for p, t in S.all_tasks()]


def status() -> str:
    listing, out, last = S.listing(), [], None
    limit = T.config().get("limits", {}).get("replace_at", 80)
    live = [s for s in listing["sessions"] if s["pane"]]
    for project, task in tasks():
        if project != last:
            out += ["" if out else None, f"{project.name}: {project_goal(project) or T.GOAL_UNSET}"]
            last = project
        out.append(f"  {task.name}: {task_line(task)}")
        missed = T.missed_sessions(task)
        records = T.load_sessions(task)
        for s in live:
            if (s["project"], s["task"]) == (project.name, task.name):
                used = percent(s)
                out.append("    " + " | ".join(filter(None, [
                    s["session"][:8] or s["pane"], s["agent"], S_NAMES.get(s["status"], s["status"]),
                    f"context {used}%{' (replace it)' if used >= limit else ''}" if used is not None else "context unknown",
                    "not saved" if s["session"] in missed else "saved",
                    "may not change code" if records.get(s["session"], {}).get("no_code") else ""])))
        ended = [m[:8] for m in missed if m not in {s["session"] for s in live}]
        if ended:
            out.append(f"    not saved, and in no known terminal: {', '.join(ended)}")
    if listing["problem"]:
        out.append(f"\nThe running sessions are not shown: {listing['problem']}")
    return "\n".join(x for x in out if x is not None)


S_NAMES = {"blocked": "waits for you", "done": "idle"}


# --------------------------------------------------------------------------- ending and replacing a session


def find(words: list[str], project: str) -> dict:
    """The running session with this ID, or the only one of this task."""
    live = [s for s in S.listing()["sessions"] if s["pane"]]
    if len(words) == 1:
        found = [s for s in live if words[0] == s["pane"] or (len(words[0]) >= 6 and s["session"].startswith(words[0]))]
        if len(found) == 1:
            return found[0]
        words = [project, words[0]]
    found = [s for s in live if [s["project"], s["task"]] == words]
    if not found:
        raise Refused(f"No running session: {' '.join(w for w in words if w)}")
    if len(found) > 1:
        rows = "\n".join(f"  {s['session'][:8] or s['pane']}  {s['agent']}, {S_NAMES.get(s['status'], s['status'])}: {s['title']}" for s in found)
        raise Refused(f"This task has {len(found)} running sessions, so nothing was ended. Give the ID of one:\n{rows}")
    return found[0]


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


def save(s: dict, task: Path) -> None:
    """The agent of the session saves its own state. If it cannot, a background agent does it."""
    sid = s["session"]
    if sid not in T.missed_sessions(task):
        return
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


def end(s: dict, seconds: float) -> None:
    if s["pane"] == os.environ.get("HERDR_PANE_ID"):
        raise Refused("A session cannot end itself. Run this in another terminal.")
    if s["agent"] not in TOOLS or not s["session"] or not s["task"]:
        raise Refused("This session has no saved messages or no task, so its state cannot be checked. End it in its terminal.")
    if not wait(s, seconds, idle):
        raise Refused(f"The agent still works after {seconds:.0f} seconds, so the session was not ended.")
    left = S.unfinished(s["pane"])
    if left:
        raise Refused(f"The terminal shows text that is not sent, or an open menu, so the session was not ended: “{left[:200]}”")
    task = T.PROJECTS / s["project"] / "tasks" / s["task"]
    save(s, task)
    # The sandbox of Codex lets the agent write these files, but not commit them.
    T.commit(task.parent.parent, [task / n for n in ("TASK.md", "candidates.md", "sessions.json")], f"Update task {task.name}")
    H.send(s["pane"], TOOLS[s["agent"]][2])
    if not wait(s, QUIT_SECONDS, lambda x: not x):
        raise Refused("The state is saved, but the agent did not end. End it in its terminal.")
    if s["pane"] in S.opened():
        H.close(s["pane"])


def replace(s: dict, seconds: float, agent: str | None, message: str) -> str:
    task = T.PROJECTS / s["project"] / "tasks" / s["task"]
    no_code = bool(T.load_sessions(task).get(s["session"], {}).get("no_code")) if s["task"] else False
    end(s, seconds)
    return S.start(s["project"], s["task"], agent or TOOLS[s["agent"]][0], message or CONTINUE, no_code)


# --------------------------------------------------------------------------- asking the memory


def ask(question: str) -> str:
    index = []
    for project, task in tasks():
        ends = [r.get("end", "")[:10] for r in T.load_sessions(task).values()]
        index.append(f"{task.relative_to(T.PROJECTS)} | {max(ends, default='')} | goal: {T.one_line(T.goal_of(T.read(task / 'TASK.md')))} | {task_line(task, 200)}")
    rules = T.read(T.REPO / "lib" / "ask.md").format(projects=T.PROJECTS, history=T.HISTORY, knowledge=T.KNOWLEDGE)
    return B.run(f"{rules}\n# All tasks: folder, last use, goal, newest state\n" + "\n".join(index) + f"\n\n# Question\n{question}\n", read=True)
