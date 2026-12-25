"""Pages: Markdown files that the user reads in the browser. Standard library only.

The list has the files that agents wrote, and the records and outputs of every task.

<data>/cards/pages/
  index.json    one record per file, newest first; there is no copy, because the page shows the file itself
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import cardlib as C
import sessionlib
import tasklib as T

sys.path.insert(0, str(T.REPO / "session-history"))
import save_sessions as S  # noqa: E402

PAGES = C.CARDS / "pages"
INDEX = PAGES / "index.json"
PAGE_ID = re.compile(r"p-[0-9a-f]{12}\Z")
KEEP = 100  # older records are removed; the files stay
FILE_BYTES = 2_000_000
LONG_ROWS, LONG_CODE, COLUMNS = 40, 10, 100  # a long reply: rows in a terminal, or lines in one code block
MARKDOWN = (".md", ".markdown")
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
            ".svg": "image/svg+xml"}
PICTURE_BYTES = 30_000_000
RECORDS = ("TASK.md", "RULES.md")  # these come first in a task
CODE_BLOCK = re.compile(r"^\s*```[^\n]*\n(.*?)^\s*```", re.S | re.M)
FILE_NAME = re.compile(r"(?:~|\.{1,2})?/?[^\s`'\"<>()\[\]{}|;:,*=，。；：（）“”、]+\.(?:md|markdown)\b", re.I)


def can_show(path: Path) -> bool:
    return path.suffix.lower() in (*MARKDOWN, *PICTURES)


def rows(text: str) -> int:
    """The number of rows that the text needs in a terminal. A Chinese character is two columns wide."""
    def width(line):
        return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
    return sum(max(1, math.ceil(width(line) / COLUMNS)) for line in text.splitlines())


def is_long(text: str) -> bool:
    return rows(text) >= LONG_ROWS or any(b.count("\n") >= LONG_CODE for b in CODE_BLOCK.findall(text))


# --------------------------------------------------------------------------- storage


def load() -> list[dict]:
    try:
        return [r for r in json.loads(T.read(INDEX) or "[]") if r["source"] == "file"]  # older versions also saved replies
    except ValueError:
        return []


def save(records: list[dict]) -> None:
    T.write_atomic(INDEX, json.dumps(records, ensure_ascii=False, indent=1) + "\n")


def put(page: dict) -> None:
    """Add a page at the top of the list, or move it there."""
    PAGES.mkdir(parents=True, exist_ok=True)
    with T.lock(PAGES):
        save(([page] + [r for r in load() if r["id"] != page["id"]])[:KEEP])


def make_id(*parts: str) -> str:
    return "p-" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:12]


def add_file(path: Path, cwd: str, agent: str, again=False) -> str:
    """The page's ID, or an empty string if the file is unchanged since it was listed."""
    pid = make_id("file", str(path))
    old = next((r for r in load() if r["id"] == pid), None)
    if old and not again and path.stat().st_mtime <= T.ts_key(old["at"]):
        return ""
    put({"id": pid, "source": "file", "title": path.name, "path": str(path), "place": C.place(cwd),
         "agent": agent, "at": T.now(), "seen": ""})
    return pid


def stamp(page: dict) -> str:
    """Changes when the text of the page changes. Empty if the file is gone."""
    try:
        return str(Path(page["path"]).stat().st_mtime_ns)
    except OSError:
        return ""


def task_files() -> list[dict]:
    """The records of every task, and the Markdown files and pictures in its outputs/ folder. They need no entry in the index."""
    out = []
    for task in T.PROJECTS.glob("*/tasks/*/TASK.md"):
        outputs = task.parent / "outputs"
        files = [task.parent / n for n in RECORDS] + [f for f in outputs.rglob("*") if can_show(f.resolve())
                                                      and not any(p.startswith(".") for p in f.relative_to(outputs).parts)]
        out += [{"id": make_id("file", str(f.resolve())), "title": f.name, "path": str(f.resolve())} for f in files if f.is_file()]
    return out


def find(pid: str) -> dict | None:
    return next((r for r in [*load(), *task_files()] if r["id"] == pid), None)


def place_of(page: dict, worktrees) -> tuple[str, str]:
    """(project, task) of the file, or of the session that wrote it if the file is outside all projects."""
    project, task = sessionlib.place(page["path"], worktrees)
    if not project:
        name, _, other = page.get("place", "").partition(" / ")
        if name and (T.PROJECTS / name / "tasks").is_dir():
            project, task = name, other
    return project, task


def view(page: dict, worktrees) -> dict:
    s = stamp(page)
    path = Path(page["path"])
    project, task = place_of(page, worktrees)
    base = T.PROJECTS.resolve() / project / "tasks" / task
    if project and task and base in path.parents:
        folder = str(path.parent.relative_to(base)).strip(".")
    else:
        folder = str(path.parent).replace(str(T.HOME), "~", 1)
    return {"id": page["id"], "title": page["title"], "path": page["path"], "project": project, "task": task, "folder": folder,
            "at": datetime.fromtimestamp(int(s) / 1e9, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if s else "", "stamp": s,
            "picture": path.suffix.lower() in PICTURES,
            "first": RECORDS[::-1].index(page["title"]) + 1 if page["title"] in RECORDS and not folder else 0, "unread": bool(s) and "seen" in page and page["seen"] != s}


def listing() -> dict:
    """The files that exist, the last changed first."""
    worktrees = sessionlib.worktree_places()
    pages = {r["id"]: r for r in [*task_files(), *load()]}
    files = [v for v in (view(p, worktrees) for p in pages.values()) if v["stamp"]]
    files.sort(key=lambda v: (int(v["stamp"]), v["id"]), reverse=True)
    return {"pages": files, "tasks": sessionlib.all_tasks()}


def text_of(page: dict) -> str | None:
    try:
        with open(page["path"], "rb") as f:
            data = f.read(FILE_BYTES + 1)
    except OSError:
        return None
    text = data[:FILE_BYTES].decode("utf-8", "replace")
    return text + ("\n\n(The file is longer. The page stops here.)" if len(data) > FILE_BYTES else "")


def picture(page: dict, src: str) -> tuple[bytes, str] | None:
    """(content, type) of the page itself, or of a picture that its Markdown names. None if there is no such picture."""
    path = Path(page["path"])
    if src:
        path = path.parent / Path(unquote(src)).expanduser()  # an absolute path replaces the folder
    try:
        kind = PICTURES.get(path.resolve().suffix.lower())  # after resolve, so that a link cannot give another type of file
        if not kind or path.stat().st_size > PICTURE_BYTES:
            return None
        return path.read_bytes(), kind
    except (OSError, RuntimeError, ValueError):
        return None


def mark_seen(pid: str, value: str) -> None:
    with T.lock(PAGES):
        records = load()
        for r in records:
            if r["id"] == pid:
                r["seen"] = value
                save(records)


# --------------------------------------------------------------------------- what an agent wrote in its last turn


def last_turn(transcript: Path, tool: str) -> tuple[dict | None, list[dict]]:
    """(the user's last request, the events after it)"""
    em = S.Emitter(tool, "")
    text = transcript.read_text("utf-8", errors="replace")
    (S.normalize_claude if tool == "claude" else S.normalize_codex)(em, text, set())
    start = max((i for i, e in enumerate(em.events) if T.is_prompt(e)), default=-1)
    return (em.events[start] if start >= 0 else None), em.events[start + 1:]


def new_files(request: dict | None, events: list[dict], reply: str, cwd: str) -> list[Path]:
    """Markdown files that the agent created, and changed files that its reply names.

    Leaves out hidden folders such as ~/.claude, where agents keep their own notes.
    """
    created, touched = [], []
    results = {e["call_id"]: e for e in events if e["kind"] == "tool_result"}
    for e in events:
        if e["kind"] != "tool_call":
            continue
        base, inp, result = e["cwd"] or cwd, e["input"], results.get(e["call_id"])
        path = str(inp.get("file_path", ""))
        if e["name"] == "Write" and result and not result["is_error"] and "created" in result["output"][:200]:
            created.append((base, path))
        patch = "\n".join(str(v) for v in inp.values() if isinstance(v, str)).replace("\\n", "\n")
        created += [(base, m) for m in re.findall(r"^\*\*\* Add File: (.+?)\s*$", patch, re.M)]
        touched += [(base, m) for m in [path, *FILE_NAME.findall(patch)] if m]

    def full(base, name):
        p = Path(name).expanduser()
        return p if p.is_absolute() else Path(base) / p

    since = T.ts_key(request["ts"]) if request else 0.0
    known = [full(*t) for t in touched]
    named = []
    for name in dict.fromkeys(FILE_NAME.findall(reply)):
        named.append(full(cwd, name))
        named += [p for p in known if str(p).endswith("/" + name.lstrip("./"))]
    out = []
    for p in [full(*c) for c in created] + named:
        try:
            p = p.resolve()
            if (p.suffix.lower() in MARKDOWN and p.is_file() and p.stat().st_mtime >= since
                    and not any(part.startswith(".") for part in p.parts) and p not in out):
                out.append(p)
        except (OSError, RuntimeError):
            continue
    return out
