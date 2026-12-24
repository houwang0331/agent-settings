"""Pages: long replies and Markdown files that the user reads in the browser. Standard library only.

<data>/cards/pages/
  index.json    one record per page, newest first
  <id>.md       the text of a reply; a file page has no copy, because the page shows the file itself
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import unicodedata
from pathlib import Path

import cardlib as C
import tasklib as T

sys.path.insert(0, str(T.REPO / "session-history"))
import save_sessions as S  # noqa: E402

PAGES = C.CARDS / "pages"
INDEX = PAGES / "index.json"
PAGE_ID = re.compile(r"p-[0-9a-f]{12}\Z")
KEEP = 100  # older pages are removed; the session history and the files still have the text
FILE_BYTES = 2_000_000
LONG_ROWS, LONG_CODE, COLUMNS = 40, 10, 100  # a long reply: rows in a terminal, or lines in one code block
MARKDOWN = (".md", ".markdown")
CODE_BLOCK = re.compile(r"^\s*```[^\n]*\n(.*?)^\s*```", re.S | re.M)
FILE_NAME = re.compile(r"(?:~|\.{1,2})?/?[^\s`'\"<>()\[\]{}|;:,*=，。；：（）“”、]+\.(?:md|markdown)\b", re.I)


def rows(text: str) -> int:
    """The number of rows that the text needs in a terminal. A Chinese character is two columns wide."""
    def width(line):
        return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
    return sum(max(1, math.ceil(width(line) / COLUMNS)) for line in text.splitlines())


def is_long(text: str) -> bool:
    return rows(text) >= LONG_ROWS or any(b.count("\n") >= LONG_CODE for b in CODE_BLOCK.findall(text))


def title_of(text: str) -> str:
    lines = [x.strip() for x in re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S).splitlines()]
    lines = [x for x in lines if re.search(r"\w", x) and not x.startswith("```")]
    best = next((x for x in lines if re.match(r"#{1,6}\s", x)), lines[0] if lines else "Reply")
    best = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", best)
    return T.one_line(re.sub(r"^[#>\-\s]+|[*`]", "", best))[:120]


# --------------------------------------------------------------------------- storage


def load() -> list[dict]:
    try:
        return json.loads(T.read(INDEX) or "[]")
    except ValueError:
        return []


def save(records: list[dict]) -> None:
    T.write_atomic(INDEX, json.dumps(records, ensure_ascii=False, indent=1) + "\n")


def put(page: dict, text: str | None = None) -> None:
    """Add a page at the top of the list, or move it there."""
    PAGES.mkdir(parents=True, exist_ok=True)
    with T.lock(PAGES):
        records = [page] + [r for r in load() if r["id"] != page["id"]]
        if text is not None:
            T.write_atomic(PAGES / f"{page['id']}.md", text)
        save(records[:KEEP])
        for old in records[KEEP:]:
            (PAGES / f"{old['id']}.md").unlink(missing_ok=True)


def make_id(*parts: str) -> str:
    return "p-" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:12]


def add_reply(text: str, session: str, cwd: str, agent: str, prompt: str) -> str:
    """The page's ID, or an empty string if this reply already has a page."""
    pid = make_id("reply", session, text)
    if any(r["id"] == pid for r in load()):
        return ""
    put({"id": pid, "source": "reply", "title": title_of(text), "prompt": prompt, "place": C.place(cwd),
         "agent": agent, "at": T.now(), "seen": ""}, text)
    return pid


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
    if page["source"] == "reply":
        return "1"
    try:
        return str(Path(page["path"]).stat().st_mtime_ns)
    except OSError:
        return ""


def view(page: dict) -> dict:
    s = stamp(page)
    out = {k: page.get(k, "") for k in ("id", "source", "title", "prompt", "place", "agent", "at", "path")}
    return {**out, "stamp": s, "unread": bool(s) and page["seen"] != s}


def text_of(page: dict) -> str | None:
    if page["source"] == "reply":
        return T.read(PAGES / f"{page['id']}.md")
    try:
        with open(page["path"], "rb") as f:
            data = f.read(FILE_BYTES + 1)
    except OSError:
        return None
    text = data[:FILE_BYTES].decode("utf-8", "replace")
    return text + ("\n\n(The file is longer. The page stops here.)" if len(data) > FILE_BYTES else "")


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


def prompt_text(event: dict | None) -> str:
    text = event["input"].get("text", "") if event else ""
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S)
    return T.one_line(re.sub(r"<[^>\n]{1,80}>", " ", text))[:300]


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
