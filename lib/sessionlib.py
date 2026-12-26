"""Agent sessions for the page: which session runs in which terminal, its messages, and what the user has read.

The messages come from the session history, which the Stop hook saves after each turn. Nothing is stored twice.

<data>/cards/
  terminals.json   terminal ID -> {tool: [session ID, time of the first link]}, written by the hooks of the agents
  seen.json        {"since": time, "sessions": {session ID: time of the newest response that the user has read}}
"""
from __future__ import annotations

import json
import re
import os
import secrets
import shlex
import sys
import threading
import time
from pathlib import Path

import weblib as C
import herdr as H
import tasklib as T

sys.path.insert(0, str(T.REPO / "session-history"))
import save_sessions  # noqa: E402

TERMINALS, SEEN, OPENED = C.DATA / "terminals.json", C.DATA / "seen.json", C.DATA / "opened.json"
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27}\Z")
DAYS = 30
MESSAGES = 100  # the newest messages of a session that the page shows
TAIL = 1_500_000  # bytes at the end of an agent's own log that are enough for its newest messages
AGENTS = {"claude": "Claude Code", "codex": "Codex"}
_cache: dict[Path, tuple] = {}
_lock = threading.Lock()


def _load(path: Path) -> dict:
    try:
        return json.loads(T.read(path) or "{}")
    except ValueError:
        return {}


# --------------------------------------------------------------------------- written by the hooks


def link(pane: str, session: str, tool: str) -> None:
    """Remember that this session runs in this terminal."""
    C.prepare()
    if _load(TERMINALS).get(pane, {}).get(tool, [""])[0] == session:
        return
    with T.lock(C.DATA):
        data = {p: {t: s for t, s in r.items() if s[0] != session} for p, r in _load(TERMINALS).items()}
        data[pane] = {**data.get(pane, {}), tool: [session, T.now()]}
        T.write_atomic(TERMINALS, json.dumps(data, indent=1) + "\n")


# --------------------------------------------------------------------------- the session history


def user_text(event: dict) -> str:
    """What the user typed. A command such as /config is saved with tags around its parts."""
    text = re.sub(r'\s*</?pasted_content id="[^"]*">\n?', "", event["input"].get("text", ""))  # marks that Claude Code adds to pasted text
    name = re.search(r"<command-name>/?(.*?)</command-name>", text, re.S)
    if name:
        args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        return f"/{name[1].strip()} {args[1].strip() if args else ''}".strip()
    return re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S).strip()


def needed_events(path: Path):
    with open(path, encoding="utf-8") as f:
        first = True
        for line in f:  # the kind is near the start, and most lines are long tool results that are not needed
            if first or re.search(r'"kind": "(prompt|reply)"|-title"', line[:300]):
                e = json.loads(line)
                first = first and not e.get("cwd")
                yield e


def read_events(events) -> dict:
    """{cwd, title, start, messages}. A message is {role, text, ts}. One to the agent has `by`: USER, COS or SCRIPT, or "" for the call
    of task-update, which a script can also send. A response has the earlier texts of its turn."""
    out = {"cwd": "", "title": "", "start": "", "messages": []}
    turn = None  # the response of the current turn
    for e in events:
        out["cwd"] = out["cwd"] or e.get("cwd", "")
        out["start"] = out["start"] or e.get("ts", "")
        if e.get("subagent"):
            continue
        if e["kind"] == "meta" and e["input"].get("title"):
            out["title"] = T.one_line(e["input"]["title"])
        elif e["kind"] == "prompt":
            turn = None  # a message from the program also ends the turn, but it is not shown
            if T.is_prompt(e) and user_text(e):
                by = T.sender(user_text(e)) if T.is_user_request(e) else ""
                out["messages"].append({"role": "user", "text": user_text(e), "ts": e["ts"], "by": by})
        elif e["kind"] == "reply" and e["output"].strip():
            if turn:
                turn["earlier"].append(turn["text"])
                turn.update(text=e["output"], ts=e["ts"])
            else:
                turn = {"role": "agent", "text": e["output"], "ts": e["ts"], "earlier": []}
                out["messages"].append(turn)
    return out


def history(path: Path) -> dict:
    s = path.stat()
    stamp = (s.st_mtime_ns, s.st_size)
    with _lock:
        if path not in _cache or _cache[path][0] != stamp:
            _cache[path] = (stamp, read_events(needed_events(path)))
        return _cache[path][1]


def own_log(sid: str, tool: str) -> Path | None:
    """The log that the agent itself writes. It is up to date during a turn, and after an error that runs no Stop hook."""
    if not SESSION_ID.match(sid):
        return None
    if tool == "claude":
        found = Path(os.environ.get("CLAUDE_CONFIG_DIR") or T.HOME / ".claude").glob(f"projects/*/{sid}.jsonl")
    else:
        found = (T.HOME / ".codex" / "sessions").glob(f"*/*/*/rollout-*-{sid}.jsonl")
    return next(iter(found), None)


def messages(s: dict) -> list[dict]:
    """The newest messages of a session from listing(), up to this moment"""
    tool = next((k for k, v in AGENTS.items() if v == s["agent"]), "")
    path = own_log(s["session"], tool) if tool else None
    if not path:
        return []
    st = path.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    with _lock:
        if path in _cache and _cache[path][0] == stamp:
            return _cache[path][1]
    out = []
    for size in (TAIL, st.st_size):  # the whole file only if its end has no message to the agent
        with open(path, "rb") as f:
            f.seek(max(0, st.st_size - size))
            data = f.read()
        if st.st_size > size:
            data = data[data.find(b"\n") + 1:]
        em = save_sessions.Emitter(tool, s["session"])
        (save_sessions.normalize_claude if tool == "claude" else save_sessions.normalize_codex)(em, data.decode("utf-8", "replace"), set())
        out = read_events(em.events)["messages"]
        if any(m["role"] == "user" and m["by"] for m in out) or st.st_size <= size:
            break
    with _lock:
        _cache[path] = (stamp, out)
    return out


def led_by(s: dict) -> str:
    """Who wrote the newest request to this agent: USER, COS, SCRIPT, or "" if there is none"""
    return next((m["by"] for m in reversed(messages(s)) if m["role"] == "user" and m["by"]), "")


def codex_titles() -> dict[str, str]:
    """session ID -> name. Codex keeps the names in one file, outside the logs of the sessions."""
    out = {}
    for line in T.read(T.HOME / ".codex" / "session_index.jsonl").splitlines():
        try:
            r = json.loads(line)
            out[r["id"]] = T.one_line(r["thread_name"])
        except (ValueError, KeyError, TypeError):
            continue
    return out


def recent() -> dict[str, tuple[str, Path]]:
    """session ID -> (tool, history file) of the last 30 days"""
    out, oldest = {}, time.time() - DAYS * 86400
    for f in sorted(T.HISTORY.glob("normalized/*/*.jsonl")):
        tool, sid = f.stem.split("-", 1)
        if f.stat().st_mtime >= oldest:
            out[sid] = (tool, f)
    return out


def chat(sid: str) -> dict | None:
    """None if the session has no saved messages yet."""
    found = recent().get(sid) if SESSION_ID.match(sid) else None
    if not found:
        return None
    messages = history(found[1])["messages"]
    return {"messages": messages[-MESSAGES:], "left_out": max(0, len(messages) - MESSAGES)}


# --------------------------------------------------------------------------- what the user has read


def seen() -> dict:
    if not SEEN.exists():
        C.prepare()
        with T.lock(C.DATA):
            if not SEEN.exists():  # responses from before the first use of the page count as read
                T.write_atomic(SEEN, json.dumps({"since": T.now(), "sessions": {}}))
    return {"since": "", "sessions": {}, **_load(SEEN)}


def mark_seen(sid: str, ts: str) -> None:
    seen()
    with T.lock(C.DATA):
        data = seen()
        if T.ts_key(ts) > T.ts_key(data["sessions"].get(sid, "")):
            data["sessions"][sid] = ts
            T.write_atomic(SEEN, json.dumps(data, indent=1) + "\n")


# --------------------------------------------------------------------------- the list


def worktree_places() -> list[tuple[Path, Path, Path]]:
    """(worktree, project, task)"""
    folders = T.projects()
    return [(Path(line.strip()), folders[p], task) for (p, _), task in T.tasks().items()
            for line in T.read(task / "worktrees.txt").splitlines() if line.strip()]


def place(cwd: str, worktrees) -> tuple[str, str]:
    """(project, task) of a folder or a file. The worktree of a task belongs to the task."""
    project, task = T.locate(cwd) if cwd else (None, None)
    if not project:
        for tree, p, t in worktrees:
            if Path(cwd) == tree or tree in Path(cwd).parents:
                project, task = p, t
    return (project.name if project else ""), (task.name if task else "")


def shown_tasks(sessions=()) -> list[list[str]]:
    """[project, task] of the tasks in the list, and [project, ""] so that a project without such a task is also there"""
    names, recent = T.shown({(s["project"], s["task"]) for s in sessions if s["pane"]})
    return sorted([*map(list, recent), *([n, ""] for n in names)])


def listing() -> dict:
    """Projects with their tasks, and the sessions that run or that have messages of the last 30 days."""
    problem, live = "", []
    try:
        live = H.sessions()
    except H.Problem as e:
        problem = str(e)
    terminals, old, read, worktrees = _load(TERMINALS), recent(), seen(), worktree_places()
    names, running = codex_titles(), {}
    for a in live:
        sid, linked = terminals.get(a["id"], {}).get(a["agent"], ("", ""))
        running[sid or a["id"]] = {**a, "session": sid, "linked": linked}
    sessions = []
    for key in {**running, **old}:
        a = running.get(key)
        sid = a["session"] if a else key
        tool, h = (old[sid][0], history(old[sid][1])) if sid in old else (a["agent"], {"cwd": "", "title": "", "start": "", "messages": []})
        messages = h["messages"]
        if not a and not messages:
            continue
        last = messages[-1] if messages else {"role": "", "ts": ""}
        status = a["status"] if a else "ended"
        unread = (last["role"] == "agent" and T.ts_key(last["ts"]) > T.ts_key(read["since"])
                  and T.ts_key(last["ts"]) > T.ts_key(read["sessions"].get(sid, "")))
        project, task = place(h["cwd"] or (a or {}).get("cwd", ""), worktrees)
        first = next((m["text"] for m in messages if m["role"] == "user"), "")
        # The CoS tells the user what the agents did for it, so their answers to the CoS need nothing from the user.
        for_user = project == T.COS or next((m["by"] for m in reversed(messages) if m["role"] == "user" and m["by"]), "USER") == "USER"
        sessions.append({
            "id": key, "pane": a["id"] if a else "", "session": sid if sid in old else "", "agent": AGENTS.get(tool, tool),
            "status": status, "project": project, "task": task, "unread": unread,
            "start": h["start"] or (a["linked"] or H.started(a["id"]) if a else ""),
            "title": h["title"] or names.get(sid) or (a or {}).get("title", "") or T.one_line(first)[:80] or "New session",
            "needs": bool(a) and (status == "blocked" or (unread and for_user and status != "working"))})
    # The newest first. The ID keeps the order the same at each call when two times are equal.
    sessions.sort(key=lambda s: (T.ts_key(s["start"]), s["id"]), reverse=True)
    return {"sessions": sessions, "tasks": shown_tasks(sessions), "problem": problem}


# --------------------------------------------------------------------------- starting a session


def agents() -> list[dict]:
    """The agents that the user can start, the default agent first"""
    return [{"name": n, "title": o.get("title") or AGENTS.get(n, n), "detail": ", ".join(str(o[k]) for k in ("model", "effort") if o.get(k))}
            for n, o in T.agents().items()]


def start(project: str, task: str, agent: str, message="", no_code=False, pane="") -> str:
    """Start an agent in a task, as `p task` does in the terminal, with an optional first message. Returns the terminal ID.

    `pane` is a terminal whose agent ended. The new agent starts there, if the terminal still exists.
    """
    if project == T.COS:
        import cos
        cos.make_folder()
    folder = T.tasks().get((project, task))
    if not folder:
        raise H.Problem("This task does not exist.")
    if agent not in T.agents():
        raise H.Problem("This agent is not in the configuration.")
    near = next((s["pane"] for s in listing()["sessions"] if s["pane"] and s["project"] == project), "")
    command = [str(T.REPO / "bin" / "p"), *(["cos"] if project == T.COS else ["task", project, task]), "--agent", agent]
    command += ["--no-code"] if no_code and project != T.COS else []
    if message:  # in a file, because a terminal cuts a long command
        C.prepare()
        f = C.DATA / f"message-{secrets.token_hex(6)}"
        T.write_atomic(f, message)
        command += ["--message-file", str(f)]
    if pane and H.run(pane, shlex.join(command)):
        return pane
    pane = H.start(str(folder), task, project, near, shlex.join(command))
    with T.lock(C.DATA):
        T.write_atomic(OPENED, json.dumps([*opened()[-200:], pane]))
    return pane


def works(sid: str) -> bool | None:
    """True if the agent of this session works now, False if not or if it is gone. None if the session has no known terminal."""
    pane, tool = next(((p, t) for p, r in _load(TERMINALS).items() for t, s in r.items() if s[0] == sid), ("", ""))
    try:
        return any(a["id"] == pane and a["agent"] == tool and a["status"] in ("working", "blocked") for a in H.sessions()) if pane else None
    except H.Problem:
        return None


def opened() -> list[str]:
    """The terminals that `start` opened. Only these are closed when their session ends."""
    data = _load(OPENED)
    return data if isinstance(data, list) else []


# --------------------------------------------------------------------------- input from the page


def unfinished(pane: str) -> str:
    """Text in the terminal's input field that the user has not sent, or the chosen line of an open menu.

    Works for agents that start the input field with ❯ or ›. The example text of an empty field is dim, so it is left out.
    """
    for line in reversed(H.screen(pane, colors=True).splitlines()):
        line = re.sub(r"\x1b\[(?:\d+;)*2m.*?(?=\x1b\[(?:0|22)?m|$)", "", line)
        line = re.sub(r"\x1b\[[0-9;:]*m", "", line).replace("\xa0", " ").strip()
        if line[:1] in ("❯", "›"):
            return line[1:].strip()
    return ""


def question(screen: str) -> str:
    """The end of the screen without marks that move or blink. Two screens with the same question give the same text."""
    lines = [" ".join(re.findall(r"\w+", line)) for line in screen.splitlines()]
    return "\n".join([line for line in lines if line][-12:])


def send(pane: str, text: str, force: bool) -> str:
    """Send a message. Returns the unfinished text of the terminal if the user must decide first."""
    left = "" if force else unfinished(pane)
    if not left:
        H.send(pane, text)
    return left


def press(pane: str, keys: list[str], shown: str) -> None:
    """Press keys. A key that answers a question is refused if the question is not the one that the user saw."""
    if set(keys) & {*"123456789", "enter", "space", "tab"} and question(H.screen(pane)) != question(shown):
        raise H.Problem("Not sent: the screen changed. Read it and press the key again.", "changed")
    H.press(pane, keys)
