"""Agent sessions for the page: which session runs in which terminal, its messages, and what the user has read.

The messages come from the session history, which the Stop hook saves after each turn. Messages to the agent that are newer come from the
agent's own log. Nothing is stored twice.

<data>/web/
  terminals.json   terminal ID -> {tool: [session ID, time of the first link]}, written by the hooks of the agents
  starts.json      terminal ID -> {at, message, no_code}: agents that `start` opened and that did not start their work yet
  stopped.json     session ID -> {project, task, agent, at}: agents that stopped without a normal end. Work that no agent could get has
                   its own ID, and also `work`, `reason`, `no_code` and `start` (the name of the agent in config.toml)
  removed.json     "project/task" -> time: tasks that the user removed from the list of the page, until a session of them starts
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

TERMINALS, OPENED = C.DATA / "terminals.json", C.DATA / "opened.json"
STARTS, STOPPED, REMOVED = C.DATA / "starts.json", C.DATA / "stopped.json", C.DATA / "removed.json"
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27}\Z")
DAYS = 30
MESSAGES = 100  # the newest messages of a session that the page shows
TAIL = 1_500_000  # bytes at the end of an agent's own log that are enough for its newest messages
AGENTS = {"claude": "Claude Code", "codex": "Codex"}
LIMIT_TEXT = re.compile(r"hit your [^\n]{0,30}limit|usage limit", re.I)
START_SECONDS = 60  # an agent that did not start its work after this time needs the user
SENT_SECONDS = 10  # an agent that does not work has a message in its log after this time, or never, for example a command
_cache: dict[Path, tuple] = {}
_sent: dict[str, list[dict]] = {}  # session ID -> messages that the page sent and that are perhaps not in the agent's own log yet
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
                by = T.sender(e["input"]["text"]) if T.is_user_request(e) else ""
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


def stopped_by_limit(s: dict) -> bool:
    """The last answer of the session is only the message of a usage limit"""
    last = (messages(s) or [None])[-1]
    return bool(last and last["role"] == "agent" and len(last["text"]) < 400 and LIMIT_TEXT.search(last["text"]))


def needs(s: dict) -> str:
    """Why it is the user's turn in this session, in the words of `p status`, or "". The page shows a red dot for it."""
    if s["status"] == "blocked":
        return "waits for you"
    if s["status"] not in ("idle", "done"):
        return ""
    if waited := not_started(s):
        return "not started" if waited > START_SECONDS else ""
    return "usage limit" if stopped_by_limit(s) else "waits for your reply"


def session_id(s: dict) -> str:
    """listing() gives a session without saved messages no session ID, for example in its first turn"""
    return s["session"] or (s["id"] if SESSION_ID.match(s["id"]) else "")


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


def remember(sid: str, text: str, at: str) -> None:
    """The page sent this message at this time. `chat` shows it until the log of the agent has it."""
    with _lock:
        _sent.setdefault(sid, []).append({"role": "user", "text": text, "ts": at, "by": T.sender(text), "waiting": True})


def not_logged(sid: str, logged: list[dict]) -> list[dict]:
    """The messages from the page that the agent's own log does not have. Codex logs a message only when it reads it, which can take long.

    A logged message can have more text: words that were already in the input field of the terminal.
    """
    with _lock:
        sent = list(_sent.get(sid, []))
    plain, logged, out = (lambda text: "".join(text.split())), list(logged), []
    for s in sent:
        found = next((m for m in logged if T.ts_key(m["ts"]) >= T.ts_key(s["ts"]) and plain(s["text"]) in plain(m["text"])), None)
        logged.remove(found) if found else out.append(s)
    if out and time.time() - T.ts_key(out[-1]["ts"]) > SENT_SECONDS and not works(sid):
        out = []
    if sent and not out:
        with _lock:
            if _sent.get(sid) == sent:  # no new message in the meantime
                del _sent[sid]
    return out


def chat(sid: str) -> dict | None:
    """The saved messages, and the newer ones to the agent. None if the session has no saved messages yet."""
    found = recent().get(sid) if SESSION_ID.match(sid) else None
    if not found:
        return None
    saved = history(found[1])["messages"]
    logged = [m for m in messages({"agent": AGENTS.get(found[0], ""), "session": sid}) if m["role"] == "user"]
    times = {m["ts"] for m in saved if m["role"] == "user"}  # a message has the same time in the log and in the history
    new, waiting = ([{**m, "text": save_sessions.redact(m["text"])} for m in part]  # the history has no secrets either
                    for part in ([m for m in logged if m["ts"] not in times], not_logged(sid, logged)))
    shown = sorted([*saved, *new], key=lambda m: T.ts_key(m["ts"])) + waiting
    return {"messages": shown[-MESSAGES:], "left_out": max(0, len(shown) - MESSAGES)}


# --------------------------------------------------------------------------- what the user has read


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


def open_tasks(sessions) -> set[tuple[str, str]]:
    """(project, task) of the sessions that run or need the user"""
    return {(s["project"], s["task"]) for s in sessions if s["pane"] or s["needs"]}


def remove_task(project: str, task: str) -> None:
    """Take a task out of the list of the page until a session of it starts. Its files stay, and `p status` still shows it."""
    if project == T.COS or (project, task) not in T.tasks():
        raise H.Problem("This task does not exist.")
    found = listing()
    if found["problem"]:
        raise H.Problem(f"Not removed: the page cannot see the running sessions. {found['problem']}")
    if (project, task) in open_tasks(found["sessions"]):
        raise H.Problem("Not removed: a session of this task runs or needs you.")
    change(REMOVED, lambda removed: {**removed, f"{project}/{task}": T.now()})


def bring_back(tasks, seen: str) -> None:
    """These tasks, as (project, task), had a session at the time `seen`. One that the user removed later stays removed."""
    names = {f"{p}/{t}" for p, t in tasks}
    if names & _load(REMOVED).keys():
        change(REMOVED, lambda removed: {k: at for k, at in removed.items() if k not in names or T.ts_key(at) > T.ts_key(seen)})


def listing() -> dict:
    """Projects with their tasks, and the sessions that run, that stopped without a normal end, or that have messages of the last 30 days."""
    problem, live = "", []
    try:
        live = H.sessions()
    except H.Problem as e:
        problem = str(e)
    terminals, old, worktrees = _load(TERMINALS), recent(), worktree_places()
    names, running = codex_titles(), {}
    for a in live:
        sid, linked = terminals.get(a["id"], {}).get(a["agent"], ("", ""))
        running[sid or a["id"]] = {**a, "session": sid, "linked": linked}
    crashed = {} if problem else stopped(running)
    sessions = []
    for key in {**running, **old, **crashed}:
        a, r = running.get(key), crashed.get(key)
        sid = a["session"] if a else key
        tool, h = (old[sid][0], history(old[sid][1])) if sid in old else (a["agent"] if a else "", {"cwd": "", "title": "", "start": "", "messages": []})
        if not a and not r and not h["messages"]:
            continue
        project, task = (r["project"], r["task"]) if r else place(h["cwd"] or (a or {}).get("cwd", ""), worktrees)
        first = next((m["text"] for m in h["messages"] if m["role"] == "user"), "")
        s = {"id": key, "pane": a["id"] if a else "", "session": sid if sid in old else "",
             "agent": r["agent"] if r else AGENTS.get(tool, tool), "status": a["status"] if a else "ended", "project": project, "task": task,
             "start": h["start"] or (r["at"] if r else a["linked"] or H.started(a["id"]) if a else ""),
             "title": h["title"] or names.get(sid) or (a or {}).get("title", "") or T.one_line(first or (r or {}).get("work", ""))[:80] or "New session"}
        s["needs"] = needs({**s, "session": sid}) if a else ("not started" if "work" in r else "stopped") if r else ""
        s["managed"] = bool((r or a and tool in AGENTS) and task and project != T.COS)  # the page can end and replace it
        s["note"] = f"No agent could get this work: {r['work']}\nThe reason: {r['reason']}" if r and "work" in r else ""
        sessions.append(s)
    # The newest first. The ID keeps the order the same at each call when two times are equal.
    sessions.sort(key=lambda s: (T.ts_key(s["start"]), s["id"]), reverse=True)
    removed = {tuple(k.split("/")) for k in _load(REMOVED)} - open_tasks(sessions)
    tasks = sorted([p, t] for p, t in T.shown(open_tasks(sessions))[1] if (p, t) not in removed)
    return {"sessions": sessions, "tasks": tasks, "problem": problem}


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
    C.prepare()
    record = {"at": T.now(), "message": message, "no_code": no_code}  # the time before the start, because the agent can be faster than this script
    if not pane or not H.run(pane, shlex.join(command)):
        pane = H.start(str(folder), task, project, near, shlex.join(command))
        with T.lock(C.DATA):
            T.write_atomic(OPENED, json.dumps([*opened()[-200:], pane]))
    change(STARTS, lambda starts: {**starts, pane: record})
    return pane


def change(path: Path, action) -> None:
    C.prepare()
    with T.lock(C.DATA):
        old = _load(path)
        new = action(old)
        if new != old:
            T.write_atomic(path, json.dumps(new, indent=1, ensure_ascii=False) + "\n")


def not_started(s: dict) -> float:
    """The seconds since `start` opened this agent, if it did not start its work yet, or 0. For example, it asks if the user trusts a folder.

    With a first message, it must have received it. Without one, it waits for the user as intended as soon as it has a session.
    """
    record, tool = _load(STARTS).get(s["pane"]), next((k for k, v in AGENTS.items() if v == s.get("agent")), "")
    if not record or not tool or (tool == "codex" and s.get("status") == "working"):  # Codex without trusted hooks has no known session
        return 0
    at = T.ts_key(record["at"])
    waited = max(time.time() - at, 0.1)
    sid, linked = _load(TERMINALS).get(s["pane"], {}).get(tool, ("", ""))
    if T.ts_key(linked) < at:  # no session, or the one that was in this terminal before
        return waited if record["message"] or tool == "claude" else 0
    if not record["message"] or any(m["role"] == "user" and T.ts_key(m["ts"]) >= at for m in messages({**s, "session": sid})):
        return 0
    return waited


def unreceived(s: dict) -> dict:
    """The work that this row of the list did not give to an agent: {work, no_code, start}, or {}"""
    if s["note"]:
        return _load(STOPPED).get(s["id"], {})
    r = _load(STARTS).get(s["pane"], {}) if not_started(s) else {}
    return {"work": r["message"], "no_code": r.get("no_code")} if r else {}


def not_given(project: str, task: str, work: str, reason: str, agent="", no_code=False, key="") -> None:
    """Keep work that no agent could get in the list, so that the user can start it again or remove it."""
    r = {"project": project, "task": task, "agent": "", "at": T.now(), "work": work, "reason": reason, "start": agent, "no_code": no_code}
    change(STOPPED, lambda all_: {**all_, key or secrets.token_hex(4): r})


def stopped(running) -> dict[str, dict]:
    """The records of stopped.json that are not solved. One is solved when a new session of the task starts, or the same one runs again."""
    out, tasks = {}, T.tasks()
    for key, r in _load(STOPPED).items():
        try:
            records = T.load_sessions(tasks[r["project"], r["task"]])
        except (KeyError, SystemExit):  # the task is gone, or its file is broken
            records = {key: {"ended": r["project"] not in {p for p, _ in tasks}}}
        newer = any(T.ts_key(x.get("start", "")) > T.ts_key(r["at"]) for x in records.values())
        if key not in running and not newer and not records.get(key, {}).get("ended"):
            out[key] = r
    return out


def terminal_of(sid: str) -> tuple[str, str]:
    """(terminal ID, tool) of a session, or ("", "")"""
    return next(((p, t) for p, r in _load(TERMINALS).items() for t, s in r.items() if s[0] == sid), ("", ""))


def own_pane() -> str:
    """The terminal of the agent that runs this command, or of the user. In the shared process of Codex, HERDR_PANE_ID can be the
    terminal of another session, but the session ID is always right."""
    sid = os.environ.get("CODEX_THREAD_ID", "")
    return (terminal_of(sid)[0] if sid else "") or os.environ.get("HERDR_PANE_ID", "")


def works(sid: str) -> bool | None:
    """True if the agent of this session works now, False if not or if it is gone. None if the session has no known terminal."""
    pane, tool = terminal_of(sid)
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
