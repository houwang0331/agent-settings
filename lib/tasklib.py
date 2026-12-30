"""Shared code for projects, tasks and their files. Standard library only.

A project is <projects>/<half year>/<project>/, such as 2026H2/anki-make, or <projects>/<project>/ for one that is used all the
time. A task folder is <project>/tasks/<task>/. The CoS has one flat folder, <projects>/cos/, that is project and task. It holds:
  TASK.md         goal, decisions (D), result (F), open work (O) and warnings (C); see taskfile.py
  RULES.md        rules (R) in the user's words
  log.md          lines that left TASK.md and RULES.md, with the reason
  sessions.json   one record per session: tool, start, end, processed_until
  worktrees.txt   one worktree path per line
  outputs/        files worth keeping
  mem/            knowledge (K_<name>.md) and procedures (S_<name>.md)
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
MEM = DATA / "mem"  # knowledge and procedures for all projects
LOCAL_CONFIG = Path(os.environ.get("AGENTIC_CONFIG", REPO / "config.local.toml"))
LOCAL_RULES = LOCAL_CONFIG.with_name("rules.local.md")  # the user's private rules, added to global/AGENTS.md

GOAL_UNSET = "(not set)"
BATCH_FILE = ".task-update-batch.json"  # of older versions; a batch is now in a .tmp- file
LOCK_FILE = ".task.lock"
NAME = re.compile(r"[a-z0-9][a-z0-9._-]*\Z")
MARKS = {"[from CoS]": "COS", "[from script]": "SCRIPT"}  # the first words of a message that the user did not write
PASTED = re.compile(r'<pasted_content id="([^"]*)">(.*?)</pasted_content id="\1">', re.S)
NOT_AGENTS = {"background", "limits"}  # parts of the configuration that are not an agent
HALF_YEAR = re.compile(r"\d{4}H[12]\Z")
COS = "cos"  # the name of the project and the task of the CoS
OWN_PROJECT = ("agent-settings", "tool-settings")  # repositories that only the project with the same name may change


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


def limit(name: str) -> float:
    return config()["limits"][name]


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
    n = 2 if HALF_YEAR.match(parts[0]) else 1
    project, rest = PROJECTS.resolve().joinpath(*parts[:n]), parts[n:]
    if parts[0] == COS and (project / "TASK.md").is_file():
        return project, project
    if len(parts) < n or not (project / "tasks").is_dir():
        return None, None
    if len(rest) >= 2 and rest[0] == "tasks" and (project / "tasks" / rest[1] / "TASK.md").is_file():
        return project, project / "tasks" / rest[1]
    return project, None


def session_place(payload: dict) -> tuple[Path | None, Path | None]:
    """(project folder, task folder) of the session that called a hook"""
    # Claude's cwd can change during a session, so the folder where it started comes first.
    for path in (os.environ.get("CLAUDE_PROJECT_DIR"), payload.get("cwd")):
        project, task = locate(path) if path else (None, None)
        if project:
            return project, task
    return None, None


def wrong_project(repo: str, project: Path | None, task: Path | None) -> str:
    """Why this project may not change the code of the repository, or "" if it may.

    A session outside every project may. A task that already has a worktree of the repository may finish its work: bin/worktree.py
    makes no new one for a wrong project, so that worktree is older than this check.
    """
    if repo not in OWN_PROJECT or not project or project.name == repo:
        return ""
    trees = [Path(x.strip()) for x in read(task / "worktrees.txt").splitlines() if x.strip()] if task else []
    if any(t.parent.resolve() == (WORKTREES / repo).resolve() and t.is_dir() for t in trees):
        return ""
    return (f"Only a task of the project {repo} may change code in the repository {repo}, and this session belongs to the project "
            f"{project.name}. Do not make the change in another way. Tell the user that the work needs a task in the project {repo}: "
            f"p task {repo} <task>")


def children(root: Path) -> list[Path]:
    """The folders in root and in its half-year folders"""
    top = sorted(p for p in root.glob("*") if p.is_dir() and not p.name.startswith("."))
    return [c for p in top for c in (sorted(x for x in p.glob("*") if x.is_dir() and not x.name.startswith("."))
                                     if HALF_YEAR.match(p.name) else [p])]


def new_place(root: Path, name: str) -> Path:
    """The folder with this name, or the place for a new one: the folder of the current half year"""
    today = datetime.now()
    return next((p for p in children(root) if p.name == name), root / f"{today.year}H{1 if today.month < 7 else 2}" / name)


def projects() -> dict[str, Path]:
    return {p.name: p for p in children(PROJECTS) if (p / "tasks").is_dir() or (p.name == COS and (p / "TASK.md").is_file())}


def tasks() -> dict[tuple[str, str], Path]:
    """(project, task) -> folder of every task, with the CoS as (cos, cos)"""
    out = {}
    for name, p in projects().items():
        if name == COS:
            out[COS, COS] = p
        else:
            out.update({(name, f.parent.name): f.parent for f in sorted(p.glob("tasks/*/TASK.md"))})
    return out


def last_use(task: Path) -> float:
    """The time of the last session, or of the last change of TASK.md"""
    return max([ts_key(r.get("end", "")) for r in load_sessions(task).values()] + [(task / "TASK.md").stat().st_mtime])


def shown(open_tasks=()) -> tuple[list[str], list[tuple[str, str]]]:
    """(projects, tasks) that were used not long ago. `open_tasks` have an open session, so they are always in it."""
    used = {key: last_use(path) for key, path in tasks().items()}
    now_, day = datetime.now().timestamp(), 86400
    recent = [k for k, t in used.items() if k in open_tasks or k[0] == COS or now_ - t < limit("show_tasks_days") * day]
    names = []
    for name, path in projects().items():
        newest = max([t for k, t in used.items() if k[0] == name] or [path.stat().st_mtime])
        if any(k[0] == name for k in recent) or now_ - newest < limit("show_projects_days") * day:
            names.append(name)
    return names, recent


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


def saved_files(project: Path, task: Path) -> list[Path]:
    """What a save commits. `mem` of the project is there because the user moves files into it; candidates.md, because older tasks had it."""
    return [task / n for n in ("TASK.md", "log.md", "sessions.json", "mem", "candidates.md")] + [project / "mem"]


def commit(project: Path, paths: list[Path], message: str) -> str:
    """Commit only the given files, and only in a project repository."""
    if project.resolve() not in [p.resolve() for p in projects().values()]:
        raise RuntimeError(f"{project} is not a project folder")
    try:
        with lock(project):  # git refuses two commits at the same time
            # All files of a folder, and also files that git knows and that are gone now
            found = git(project, "ls-files", "-z", "-co", "--exclude-standard", "--", *(str(p.relative_to(project)) for p in paths))
            names = sorted({n for n in found.split("\0") if n})
            if not names:
                return "nothing to commit"
            git(project, "add", "-A", "--", *names)
            if not git(project, "status", "--porcelain", "--", *names):
                return "nothing to commit"
            git(project, "commit", "-q", "-m", message, "--", *names)
        return "committed"
    except (RuntimeError, OSError) as e:  # for example, a sandbox that protects .git
        return f"files saved but NOT committed ({e})"


def goal_of(text: str) -> str:
    m = re.search(r"^# Goal\n(.*?)(?=^# |\Z)", text, re.S | re.M)
    return m[1].strip() if m else ""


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


def iter_events(path: Path, skip_broken=False):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError:
                    if not skip_broken:
                        raise


def subagent_reports(sid: str) -> list[dict]:
    """The last text of each subagent of a Claude Code session, as events. One that got more work later has several.

    They come from the copy of the native logs, because the normalized history does not say which subagent wrote a text.
    """
    out = []
    for f in sorted(HISTORY.glob(f"raw/claude/*/{sid}/{sid}/subagents/**/*.jsonl")):
        last = None
        for r in iter_events(f, skip_broken=True):  # the native log can end in the middle of a line
            content = (r.get("message") or {}).get("content")
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            if r.get("type") == "assistant":
                texts = [b["text"] for b in blocks if b.get("type") == "text"]
                if texts:
                    last = {"ts": r.get("timestamp", ""), "kind": "report", "input": {}, "output": "\n".join(texts)}
                if any(b.get("type") == "tool_use" for b in blocks):
                    last = None  # the text was only a comment before more work
            elif r.get("type") == "user" and last and not any(b.get("type") == "tool_result" for b in blocks):
                out.append(last)
                last = None
        out += [last] if last else []
    return out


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
    """USER, COS or SCRIPT: who wrote a prompt, with or without the marks that Claude Code puts around a long message.

    A message of the CoS or a script is one block as a whole. If there is more text around the block, the user pasted it.
    """
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S).strip()
    block = PASTED.fullmatch(text)
    text = block[2] if block else text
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
