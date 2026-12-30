"""The CoS (chief of staff), the agent that manages the tasks: its folder, work that waits, and who talks to an agent now.

<data>/watch/
  queue.json   work that waits for a free place or for a busy agent, the oldest first; bin/watch.py starts it
  state.json   what bin/watch.py knows between two rounds
  watch.lock   held by the script that runs
  watch.log    what it did
  cos.lock     held for a moment by a `p cos` that starts the CoS
  cos.json     the process and the terminal of the CoS that `p cos` started last
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import herdr as H
import sessionlib as S
import taskfile as F
import tasklib as T

FOLDER = T.DATA / "watch"
QUEUE = FOLDER / "queue.json"
CLAIM = FOLDER / "cos.json"
OTHER = {"claude": "codex", "codex": "claude"}
COVERED = "The user may not have replied to your last answer. If it had an open question, ask it again at the end of your next answer."
AGENTS_MD = """# cos

This folder belongs to the CoS, the agent that manages all tasks. If this session did not start with a "Task context loaded" message, the
start hook did not run. Then read `~/repos/agent-settings/cos.md`, `RULES.md` and `TASK.md`, and tell the user that the start hook did not run.

## Goal
Manage the task agents of the user.

## Decisions

## Rules
"""


# --------------------------------------------------------------------------- who works, who talks


def process_start(pid: int) -> str:
    """When this process started, or "" if it is gone. A process ID is used again, but not with the same time."""
    r = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    return r.stdout.strip()


def claimed() -> str:
    """The terminal where `p cos` started a CoS whose process still exists, or "". Herdr shows an agent only some seconds after its start."""
    try:
        c = json.loads(T.read(CLAIM) or "{}")
        return c["pane"] if c["started"] and process_start(c["pid"]) == c["started"] else ""
    except (ValueError, KeyError, TypeError):
        return ""


def running(own="") -> str:
    """The terminal of a CoS that runs or starts now, or "". `own` is a terminal that does not count."""
    panes = [s["pane"] for s in S.listing()["sessions"] if s["pane"] and s["project"] == T.COS]
    return next((p for p in [*panes, claimed()] if p and p != own), "")


def claim() -> str:
    """Make this process the only CoS. Returns the terminal of the CoS if there is one already, or "".

    `p cos` becomes the agent, so the process ID stays the same. When the agent ends or crashes, the claim is not valid any more.
    """
    FOLDER.mkdir(parents=True, exist_ok=True)
    with open(FOLDER / "cos.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        pane = running()
        if not pane:
            T.write_atomic(CLAIM, json.dumps({"pid": os.getpid(), "started": process_start(os.getpid()), "pane": os.environ["HERDR_PANE_ID"]}))
        return pane


def busy(sessions: list[dict]) -> int:
    """How many task agents work. One that waits for the user does not count."""
    return sum(s["status"] == "working" and bool(s["task"]) and s["project"] != T.COS for s in sessions)


def user_talks(s: dict) -> bool:
    """The user wrote to this agent directly, not long ago"""
    last = max((T.ts_key(m["ts"]) for m in S.messages(s) if m["role"] == "user" and m["by"] == "USER"), default=0.0)
    return time.time() - last < T.limit("cos_quiet_hours") * 3600


def by_agent() -> bool:
    """An agent runs this command, and not the user"""
    return bool(os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID"))


# --------------------------------------------------------------------------- usage limits


def at_limit(tool: str) -> bool:
    """The newest numbers of this tool say that a usage limit is reached. False if there are no numbers."""
    try:
        if tool == "claude":  # written by statusline.py
            files = list((T.DATA / "context").glob("*.json"))
            limits = json.loads(T.read(max(files, key=lambda f: f.stat().st_mtime))).get("limits", []) if files else []
        elif tool == "codex":
            files = sorted((T.HOME / ".codex" / "sessions").glob("*/*/*/rollout-*.jsonl"))[-1:]
            lines = [line for f in files for line in T.read(f).splitlines() if '"token_count"' in line]
            found = (json.loads(lines[-1])["payload"].get("rate_limits") or {}) if lines else {}
            limits = [[x.get("used_percent", 0), x.get("resets_at", 0)] for x in (found.get("primary"), found.get("secondary")) if x]
        else:
            return False
        return any(used >= 100 and reset > time.time() for used, reset in limits)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def choose_agent() -> str:
    """The default agent, or the other tool while the default one is at its limit"""
    names = list(T.agents())
    other = OTHER.get(names[0])
    return other if other in names and at_limit(names[0]) and not at_limit(other) else names[0]


# --------------------------------------------------------------------------- work that waits


def queue() -> list[dict]:
    try:
        return json.loads(T.read(QUEUE) or "[]")
    except ValueError:
        return []


def change_queue(change) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    with T.lock(FOLDER):
        T.write_atomic(QUEUE, json.dumps(change(queue()), indent=1, ensure_ascii=False) + "\n")


def add(**work) -> None:
    """work: project, task, message, and `session` for a running agent or `agent` and `no_code` for a new one"""
    change_queue(lambda q: [*q, {"id": secrets.token_hex(4), "at": T.now(), **work}])


def remove(work: dict) -> None:
    change_queue(lambda q: [x for x in q if x["id"] != work["id"]])


# --------------------------------------------------------------------------- the folder and the script


def make_folder() -> Path:
    folder = T.PROJECTS / T.COS
    if (folder / "TASK.md").is_file():
        return folder
    if folder.exists() and any(folder.iterdir()):
        raise SystemExit(f"{folder} exists and is not the folder of the CoS. Give it another name first.")
    folder.mkdir(parents=True, exist_ok=True)
    T.git(folder, "init", "-q", "-b", "main")
    files = {"AGENTS.md": AGENTS_MD, "TASK.md": F.new("Manage the task agents of the user."), "RULES.md": "# Rules\n",
             "mem/.gitkeep": "", "sessions.json": "{}\n", ".gitignore": f"{T.LOCK_FILE}\n.tmp-*\n.DS_Store\n",
             "outputs/.gitkeep": ""}
    for name, text in files.items():
        T.write_atomic(folder / name, text)
    (folder / "CLAUDE.md").symlink_to("AGENTS.md")
    T.commit(folder, [folder / n for n in [*files, "CLAUDE.md"]], "Create the folder of the CoS")
    return folder


def ensure_watch() -> None:
    """Start the script that watches the agents, if it does not run and the user has a CoS"""
    if not (T.PROJECTS / T.COS / "TASK.md").is_file() or os.environ.get("AGENTIC_NO_WATCH"):
        return
    FOLDER.mkdir(parents=True, exist_ok=True)
    with open(FOLDER / "watch.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "CODEX_THREAD", "HERDR_PANE", "HERDR_TAB", "AGENTIC_NO_CODE"))
           or k == "CLAUDE_CONFIG_DIR"}
    with open(FOLDER / "watch.log", "a") as log:
        subprocess.Popen([sys.executable, str(T.REPO / "bin" / "watch.py")], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, cwd=T.HOME, env=env)


# --------------------------------------------------------------------------- giving work


def send(s: dict, text: str) -> None:
    """Send work to an idle agent. If it covers an answer without a reply, the agent repeats an open question of that answer."""
    s = {**s, "session": S.session_id(s)}
    if T.sender(text) != "USER" and S.needs(s) == "waits for your reply" and any(m["role"] == "agent" for m in S.messages(s)):
        text += f"\n\n{COVERED}"
    H.send(s["pane"], text)


def give(s: dict, text: str, agreed: bool) -> str:
    """Send work to an agent that runs, or save it until the agent can take it. Returns what happened."""
    import manage as M
    if s["project"] == T.COS or not s["task"]:
        raise M.Refused("Work can only go to the agent of a task.")
    if user_talks(s) and not agreed:
        raise M.Refused("The user talks to this agent directly. Ask the user first, and then use --user-agreed.")
    sessions = S.listing()["sessions"]
    free = s["status"] in ("idle", "done") and not S.not_started(s) and not S.unfinished(s["pane"])
    if free and busy(sessions) < T.limit("max_agents") and not any(q["project"] == s["project"] and q["task"] == s["task"] for q in queue()):
        send(s, text)
        return f"Sent to {s['session'][:8] or s['pane']}"
    add(project=s["project"], task=s["task"], session=s["session"], message=text, agreed=agreed)
    return "Saved. It is sent when the agent is idle and fewer than " + f"{T.limit('max_agents')} agents work."


def overview() -> str:
    """Work that waits, for `p status`"""
    return "\n".join(f"  {q['project']}/{q['task']}, since {datetime.fromtimestamp(T.ts_key(q['at'])):%H:%M}: {T.one_line(q['message'])[:100]}"
                     for q in queue())
