"""Shared code for projects, tasks and their files. Standard library only.

A task folder is <projects>/<project>/tasks/<task>/ and holds:
  TASK.md         goal, then append-only decision (D) and state (S) entries
  RULES.md        append-only rules (R) in the user's words
  candidates.md   possible knowledge (K) and procedures (P), with the result of each one
  sessions.json   one record per session: tool, start, end, processed_until
  worktrees.txt   one worktree path per line
  outputs/        files worth keeping
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import subprocess
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME = Path.home()
PROJECTS = Path(os.environ.get("AGENTIC_PROJECTS", HOME / "projects"))
REPOS = Path(os.environ.get("AGENTIC_REPOS", HOME / "repos"))
WORKTREES = Path(os.environ.get("AGENTIC_WORKTREES", HOME / "wt"))
DATA = Path(os.environ.get("AGENTIC_DATA", HOME / "data" / "agentic-code"))
HISTORY = Path(os.environ.get("SESSION_HISTORY_ROOT", DATA / "session-history"))
KNOWLEDGE = DATA / "knowledge"
LOCAL_CONFIG = Path(os.environ.get("AGENTIC_CONFIG", REPO / "config.local.toml"))
LOCAL_RULES = LOCAL_CONFIG.with_name("rules.local.md")  # the user's private rules, added to global/AGENTS.md

GOAL_UNSET = "(not set)"
BATCH_FILE = ".task-update-batch.json"  # of older versions; a batch is now in a .tmp- file
LOCK_FILE = ".task.lock"
NAME = re.compile(r"[a-z0-9][a-z0-9._-]*\Z")
ENTRY = re.compile(r"^- ([DSRKP])(\d+) \| ")
BY_COS = "By CoS. "  # starts the text of a decision that the CoS (chief of staff) made, and not the user
REPLACES = re.compile(rf"\| (?:{re.escape(BY_COS)})?Replaces ([DR]\d+)\.")
MARKS = {"[from CoS]": "COS", "[from script]": "SCRIPT"}  # the first words of a message that the user did not write
NOT_AGENTS = {"background", "limits"}  # parts of the configuration that are not an agent


# --------------------------------------------------------------------------- configuration


def config() -> dict:
    """config.toml, with the values of config.local.toml in place of the shared ones"""
    out = tomllib.loads(read(REPO / "config.toml"))
    for key, value in tomllib.loads(read(LOCAL_CONFIG)).items():
        out[key] = {**out.get(key, {}), **value} if isinstance(value, dict) else value
    return out


def agents() -> dict[str, dict]:
    """name -> settings of every agent in the configuration, the default agent first"""
    c = config()
    found = {k: v for k, v in c.items() if isinstance(v, dict) and k not in NOT_AGENTS}
    first = c.get("default_agent", "claude")
    if first not in found:
        raise ValueError(f"config: there is no part [{first}] for the default agent")
    return {first: found[first], **found}


# --------------------------------------------------------------------------- files


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def read(path: Path) -> str:
    try:
        return path.read_text("utf-8")
    except FileNotFoundError:
        return ""


@contextlib.contextmanager
def lock(folder: Path):
    """Hooks and skills of parallel sessions change the same files, one at a time."""
    with open(folder / LOCK_FILE, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def one_line(text: str) -> str:
    return " ".join(str(text).split())


# --------------------------------------------------------------------------- time


def ts_key(ts: str) -> float:
    try:
        d = datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return (d if d.tzinfo else d.astimezone()).timestamp()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def local_minute(ts: str = "") -> str:
    d = datetime.fromtimestamp(ts_key(ts)) if ts_key(ts) else datetime.now()
    return d.strftime("%Y-%m-%d %H:%M")


# --------------------------------------------------------------------------- finding projects and tasks


def locate(path) -> tuple[Path | None, Path | None]:
    """(project folder, task folder) that contain path. Either can be None."""
    try:
        parts = Path(path).resolve().relative_to(PROJECTS.resolve()).parts
    except ValueError:
        return None, None
    if not parts:
        return None, None
    project = PROJECTS.resolve() / parts[0]
    if not (project / "tasks").is_dir():
        return None, None
    if len(parts) >= 3 and parts[1] == "tasks" and (project / "tasks" / parts[2] / "TASK.md").is_file():
        return project, project / "tasks" / parts[2]
    return project, None


def check_name(kind: str, name: str) -> str:
    if not NAME.match(name):
        raise SystemExit(f"{kind} name '{name}' is not valid: use lowercase letters, digits, '-', '_' and '.'")
    return name


# --------------------------------------------------------------------------- git


def git(folder: Path, *args, check=True) -> str:
    r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def commit(project: Path, paths: list[Path], message: str) -> str:
    """Commit only the given files, and only in a project repository."""
    if project.resolve().parent != PROJECTS.resolve():
        raise RuntimeError(f"{project} is not a project folder")
    names = [str(p.relative_to(project)) for p in paths if p.exists()]
    try:
        with lock(project):  # git refuses two commits at the same time
            git(project, "add", "--", *names)
            if not git(project, "status", "--porcelain", "--", *names):
                return "nothing to commit"
            git(project, "commit", "-q", "-m", message, "--", *names)
        return "committed"
    except (RuntimeError, OSError) as e:  # for example, a sandbox that protects .git
        return f"files saved but NOT committed ({e})"


# --------------------------------------------------------------------------- entries


def entries(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        m = ENTRY.match(line)
        if m:
            r = REPLACES.search(line)
            out.append({"id": m[1] + m[2], "type": m[1], "line": line, "replaces": r[1] if r else None,
                        "by_cos": f"| {BY_COS}" in line})
    return out


def next_id(text: str, kind: str) -> str:
    return kind + str(max([int(e["id"][1:]) for e in entries(text) if e["type"] == kind], default=0) + 1)


def append_entry(path: Path, kind: str, text: str, ts: str = "", session: str = "", replaces: str = "", by_cos=False) -> str:
    body = read(path)
    if replaces and replaces not in {e["id"] for e in entries(body)}:
        raise SystemExit(f"{replaces} does not exist in {path.name}")
    if replaces and replaces[0] != kind:
        raise SystemExit(f"a {kind} entry cannot replace {replaces}")
    eid = next_id(body, kind)
    fields = [f"- {eid}", local_minute(ts)] + ([session[:8]] if session else [])
    line = " | ".join(fields + [(BY_COS if by_cos else "") + (f"Replaces {replaces}. " if replaces else "") + one_line(text)])
    write_atomic(path, (body.rstrip("\n") + "\n" if body.strip() else "") + line + "\n")
    return eid


def goal_of(text: str) -> str:
    m = re.search(r"^# Goal\n(.*?)(?=^# |\Z)", text, re.S | re.M)
    return m[1].strip() if m else ""


def compact_task(text: str, limit: int, path: Path) -> str:
    """All of TASK.md if it fits. Otherwise the goal, the valid decisions and the newest states."""
    if len(text) <= limit:
        return text
    es = entries(text)
    replaced = {e["replaces"] for e in es}
    note = f"(TASK.md is long, so replaced decisions and older entries are left out. Full file: {path})"
    head = f"# Goal\n{goal_of(text)}\n\n{note}\n"
    room = limit - len(head) - 60
    decisions = [e["line"] for e in es if e["type"] == "D" and e["id"] not in replaced]
    states = [e["line"] for e in es if e["type"] == "S"]

    def newest(lines, budget):
        kept = []
        for line in reversed(lines):
            if len(line) + 1 > budget:
                break
            kept.insert(0, line)
            budget -= len(line) + 1
        return kept

    kept_s = newest(states, room // 4)
    kept_d = newest(decisions, room - sum(len(x) + 1 for x in kept_s))
    if len(kept_d) < len(decisions):
        head += f"({len(decisions) - len(kept_d)} older valid decisions did not fit. Read the full file.)\n"
    return head + "\n".join(["", "# Decisions", *kept_d, "", "# Newest states", *kept_s, ""])


# --------------------------------------------------------------------------- sessions


def load_sessions(task: Path) -> dict:
    try:
        return json.loads(read(task / "sessions.json") or "{}")
    except ValueError:
        raise SystemExit(f"{task / 'sessions.json'} is not valid JSON; repair it first")


def store_sessions(task: Path, data: dict) -> None:
    write_atomic(task / "sessions.json", json.dumps(data, indent=2, sort_keys=True) + "\n")


def touch_session(task: Path, sid: str, tool: str, ended=False) -> None:
    with lock(task):
        data = load_sessions(task)
        rec = data.setdefault(sid, {"tool": tool, "start": now(), "end": "", "processed_until": ""})
        rec["end"] = now()
        if os.environ.get("AGENTIC_NO_CODE"):
            rec["no_code"] = True
        rec.pop("ended", None)
        if ended:
            rec["ended"] = True
        store_sessions(task, data)


def history_files() -> dict[str, Path]:
    """session id -> normalized history file (the newest one, if there are several)."""
    out = {}
    for f in sorted(HISTORY.glob("normalized/*/*.jsonl")):
        out[f.stem.split("-", 1)[1]] = f
    return out


def iter_events(path: Path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def session_cwd(path: Path) -> str:
    for e in iter_events(path):
        if e.get("cwd"):
            return e["cwd"]
    return ""


def is_prompt(e: dict) -> bool:
    """Text that the user typed. Leaves out harness messages."""
    return e["kind"] == "prompt" and not e.get("subagent") and not e["input"].get("text", "").lstrip().startswith(
        ("<task-notification", "<local-command", "<system-reminder"))


def sender(text: str) -> str:
    """USER, COS or SCRIPT: who wrote a prompt"""
    return next((who for mark, who in MARKS.items() if text.lstrip().startswith(mark)), "USER")


def is_user_request(e: dict) -> bool:
    """A request to the agent. Leaves out harness messages and the call of task-update itself."""
    return is_prompt(e) and not re.match(r"(<command-(message|name)>/?|[/$])task-update\b", e["input"].get("text", "").lstrip())


def missed_sessions(task: Path, current: str = "") -> list[str]:
    """Sessions with a user request that task-update has not processed."""
    files, out = history_files(), []
    for sid, rec in load_sessions(task).items():
        if sid == current or sid not in files:
            continue
        done = ts_key(rec.get("processed_until", ""))
        if any(is_user_request(e) and ts_key(e["ts"]) > done for e in iter_events(files[sid])):
            out.append(sid)
    return out


def in_use(task: Path, sid: str, path: Path) -> bool:
    """True if the agent of this session works at this moment, so a part of its turn is missing in the history.

    This is for a session outside Herdr. It cannot tell a crash from an agent that works, so it believes only a new message.
    """
    rec = load_sessions(task).get(sid, {})
    last = max((ts_key(e["ts"]) for e in iter_events(path) if is_prompt(e)), default=0.0)
    return not rec.get("ended") and last > ts_key(rec.get("end", "")) and datetime.now().timestamp() - last < 120
