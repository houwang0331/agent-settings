"""The form of TASK.md and log.md, and the changes that agents make in them. Standard library only.

TASK.md has the goal and four parts. Each line has an ID, a time, a session and a text:
  # Decisions   D   valid decisions with their reason
  # Result      F   files in outputs/ and mem/, and findings
  # Open        O   what is left, in order
  # Careful     C   what failed, and facts that cost time

An agent never writes the file. It names single changes, and this code makes them. A line that nobody names stays, so sessions that run
at the same time do not remove lines of each other. A line that leaves moves to log.md with the reason. No session loads log.md.
"""
from __future__ import annotations

import re
from pathlib import Path

import tasklib as T

PARTS = {"D": "Decisions", "F": "Result", "O": "Open", "C": "Careful"}
LINE = re.compile(r"^- ([A-Z])(\d+) \| ")
BY_COS = "By CoS. "  # starts the text of a decision that came through the CoS (chief of staff), and not directly from the user
MEM_FILE = re.compile(r"mem/[KS]_[A-Za-z0-9][A-Za-z0-9._-]*\.md")
MEM_PATH = re.compile(r"[\w./~-]*\bmem/([KS]_[\w.-]*\.md)")
LOG_HEAD = "# Log\n\nLines that left the files next to this one, and why. No session loads this file.\n"


class Wrong(Exception):
    """A change that is not possible. The text is for the agent."""


# --------------------------------------------------------------------------- lines


def new(goal: str) -> str:
    return f"# Goal\n{goal}\n" + "".join(f"\n# {name}\n" for name in PARTS.values())


def lines(text: str, kind="") -> list[str]:
    """The lines with an ID, or only those of one kind, such as O"""
    return [x for x in text.splitlines() if (m := LINE.match(x)) and kind in ("", m[1])]


def text_of(row: str) -> str:
    return re.sub(r"^- [A-Z]\d+ \| [\d: -]+ \| (?:[0-9a-f]{8} \| )?", "", row)


def id_of(line: str) -> str:
    m = LINE.match(line)
    return m[1] + m[2] if m else ""


def next_id(kind: str, *texts: str) -> str:
    """An ID is never used again, so the texts must include log.md."""
    return kind + str(max((int(id_of(x)[1:]) for t in texts for x in lines(t, kind)), default=0) + 1)


def line(eid: str, text: str, ts="", session="") -> str:
    return " | ".join([f"- {eid}", T.local_minute(ts), *([session[:8]] if session else []), T.one_line(text)])


def insert(text: str, heading: str, row: str, before="") -> str:
    """Add a line at the end of a part, or before the line with the ID `before`. A missing part is added."""
    rows = text.rstrip("\n").split("\n") if text.strip() else []
    if before:
        at = next((i for i, x in enumerate(rows) if id_of(x) == before), None)
        if at is None:
            raise Wrong(f"{before} is not in the file")
    else:
        if heading not in rows:
            rows += [*([""] if rows else []), heading]
        start, level = rows.index(heading) + 1, len(heading.split(" ")[0])
        at = next((i for i in range(start, len(rows)) if re.match(rf"#{{1,{level}}} ", rows[i])), len(rows))
        while at > start and not rows[at - 1].strip():
            at -= 1
    return "\n".join([*rows[:at], row, *rows[at:]]) + "\n"


def take(text: str, eid: str) -> tuple[str, str]:
    """(the text without this line, the line)"""
    rows = text.split("\n")
    at = next((i for i, x in enumerate(rows) if id_of(x) == eid), None)
    if not eid or at is None:
        raise Wrong(f"{eid or 'A line without an ID'} is not in the file")
    return "\n".join(rows[:at] + rows[at + 1:]), rows[at]


def logged(old: str, why: str, ts="", session="") -> str:
    return f"{old}\n  - " + " | ".join([T.local_minute(ts), *([session[:8]] if session else []), T.one_line(why)])


def add_to_log(folder: Path, rows: list[str]) -> None:
    if rows:
        T.write_atomic(folder / "log.md", (T.read(folder / "log.md") or LOG_HEAD).rstrip("\n") + "\n\n" + "\n".join(rows) + "\n")


# --------------------------------------------------------------------------- changes


def change(task: Path, items: list[dict], any_decision=False) -> tuple[str, list[str], dict[str, str]]:
    """(the new TASK.md, new lines for log.md, new files in mem/) after these changes. Writes nothing.

    An item has one of `add` (a part), `remove` (an ID), `change` (an O line) or `file` (a path in mem/). Raises Wrong.
    `any_decision` also lets a decision leave that no other one replaces.
    """
    text, old_log = T.read(task / "TASK.md"), T.read(task / "log.md")
    log, files = [], {}
    for e in (x for x in items if "file" in x):
        if not MEM_FILE.fullmatch(e["file"]):
            raise Wrong(f"{e['file']} is not a path such as mem/K_<name>.md or mem/S_<name>.md")
        if (task / e["file"]).exists() or e["file"] in files:
            raise Wrong(f"{e['file']} exists already. Use another name")
        files[e["file"]] = e["text"].strip() + "\n"
    for e in items:
        ts, session = e.get("ts", ""), e.get("session", "")
        if "add" in e:
            kind, body = e["add"], e["text"]
            eid = next_id(kind, text, old_log, *log)
            if e.get("replaces"):
                text, old = take(text, e["replaces"])
                log.append(logged(old, f"replaced by {eid}", ts, session))
                body = f"Replaces {e['replaces']}. " + (f"The user said: \"{T.one_line(e['user_words'])}\". " if e.get("by_cos") else "") + body
            if kind == "F":
                gone = [p for p in re.findall(r"(?<![\w./~-])(?:outputs|mem)/[\w./-]*\.md\b", body) if p not in files and not (task / p).exists()]
                if gone:
                    raise Wrong(f"{gone[0]} does not exist")
            text = insert(text, f"# {PARTS[kind]}", line(eid, (BY_COS if e.get("by_cos") else "") + body, ts, session), e.get("before", ""))
        elif "remove" in e:
            if e["remove"].startswith("D") and not any_decision:
                raise Wrong(f"{e['remove']} is a decision, and it leaves only when a new decision replaces it")
            text, old = take(text, e["remove"])
            log.append(logged(old, e["reason"], ts, session))
        elif "change" in e:
            if not e["change"].startswith("O"):
                raise Wrong(f"{e['change']} cannot change. Only the lines in Open can")
            rows = text.split("\n")
            _, old = take(text, e["change"])
            rows[rows.index(old)] = line(e["change"], e["text"], ts, session)
            text = "\n".join(rows)
            log.append(logged(old, "changed", ts, session))
    return text, log, files


def current_paths(project: Path, task: Path, text: str) -> str:
    """Correct the path of each K_ and S_ file that the user moved to the project or to all projects, or back."""
    shared = f"~/{T.MEM.relative_to(T.HOME)}" if T.MEM.is_relative_to(T.HOME) else str(T.MEM)
    places = [(task / "mem", "mem"), (project / "mem", "../../mem"), (T.MEM, shared)]

    def path(m: re.Match) -> str:
        if (task / Path(m[0]).expanduser()).is_file():
            return m[0]
        return next((f"{shown}/{m[1]}" for folder, shown in places if (folder / m[1]).is_file()), m[0])
    return "\n".join(MEM_PATH.sub(path, x) if LINE.match(x) else x for x in text.split("\n"))


def not_mentioned(task: Path, text: str, files=()) -> list[str]:
    """The Markdown files in outputs/ and mem/ that TASK.md does not name. The name of a folder counts for all files in it."""
    found = {str(f.relative_to(task)) for d in ("outputs", "mem") for f in (task / d).rglob("*.md") if f.is_file()} | set(files)

    def named(path: str) -> bool:  # a path in another folder, such as ~/other/outputs/a.md, does not count
        return bool(re.search(rf"(?<![\w./~-]){re.escape(path)}(?![\w-])", text))
    return sorted(f for f in found if not named(f) and not any(named(f"{d}/") for d in list(Path(f).parents)[:-2]))


# --------------------------------------------------------------------------- the form before 2026-12-29


def upgrade(task: Path) -> bool:
    """Change a TASK.md with one list of decisions (D) and states (S) to the new form. The caller holds the lock.

    The complete old text moves to log.md. The valid decisions stay, the newest state becomes the first line of Open, and the candidates
    without a result become lines of Careful.
    """
    text = T.read(task / "TASK.md")
    if not re.search(r"^# Log$", text, re.M):
        return False
    old = text.split("\n# Log", 1)[1].strip("\n")
    candidates = T.read(task / "candidates.md")
    replaced = set(re.findall(rf"^- D\d+ \|.*?\| (?:{re.escape(BY_COS)})?Replaces (D\d+)\.", old, re.M))
    done = set(re.findall(r"^  - ([KP]\d+) result ", candidates, re.M))
    out = new(T.goal_of(text))
    for x in lines(old, "D"):
        if id_of(x) not in replaced:
            out = insert(out, "# Decisions", x)
    for x in lines(old, "S")[-1:]:
        out = insert(out, "# Open", re.sub(r"^- S\d+", "- O1", x))
    for n, x in enumerate((x for x in lines(candidates) if id_of(x) not in done), 1):
        out = insert(out, "# Careful", re.sub(r"^- [KP]\d+", f"- C{n}", x))
    parts = [f"## {name}, until {T.local_minute()}\n\n{body}" for name, body in
             (("TASK.md in the old form", old), ("candidates.md", candidates.replace("# Candidates\n", "", 1).strip("\n"))) if body.strip()]
    add_to_log(task, ["\n\n".join(parts)] if parts else [])
    T.write_atomic(task / "TASK.md", out)
    (task / "candidates.md").unlink(missing_ok=True)
    return True
