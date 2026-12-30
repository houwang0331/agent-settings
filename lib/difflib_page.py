"""The changed code in the worktrees of a task, for the view "Changes" of the page. It only reads. Standard library only.

A browser names the project, the task and the number of a worktree, never a folder, and it gets only files that are in the list of changes.
Git runs without the programs that a repository can set for showing differences, and without locks that would disturb the agent.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path

import tasklib as T

FILE_BYTES = 5_000_000  # a larger file shows only its name, as a binary file does
KEEP_SECONDS = 60  # the changes that no browser asks for leave the memory after this time, at the next check
GIT = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", f"core.bigFileThreshold={FILE_BYTES}",
       "-c", "diff.suppressBlankEmpty=false", "-c", "core.quotePath=false",
       "-c", "diff.autoRefreshIndex=false"]  # `git diff` writes the index in spite of --no-optional-locks
DIFF = ["diff", "--raw", "-p", "-z", "--no-abbrev", "--full-index", "-M", "-U3", "--inter-hunk-context=0", "--no-color", "--no-ext-diff",
        "--no-textconv", "--no-relative", "--submodule=short", "--ignore-submodules=dirty", "--src-prefix=a/", "--dst-prefix=b/"]
KINDS = {"A": "new", "D": "deleted", "R": "renamed"}
ESCAPES = {7: b"\\a", 8: b"\\b", 9: b"\\t", 10: b"\\n", 11: b"\\v", 12: b"\\f", 13: b"\\r", 34: b'\\"', 92: b"\\\\"}
HUNK = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_saved: dict[tuple[Path, str], dict] = {}  # (worktree, "all" or "uncommitted") -> the last answer of _look()
_locks: dict[tuple[Path, str], threading.Lock] = {}
_lock = threading.Lock()


class Problem(Exception):
    """The text is for the user."""


# --------------------------------------------------------------------------- worktrees


def trees(task: Path) -> dict[int, Path]:
    """The worktrees of a task that exist. The number is the place in worktrees.txt, so it stays when another worktree is deleted."""
    paths = [Path(line.strip()) for line in T.read(task / "worktrees.txt").splitlines()]
    return {i: p for i, p in enumerate(paths) if p.is_absolute() and (p / ".git").exists()}


def tree_names(task: Path) -> list[list]:
    """[number, name] of each worktree. The name is the one of the repository, or longer if two are from the same repository."""
    found = trees(task)
    repos = [p.parent.name for p in found.values()]
    return [[i, p.parent.name if repos.count(p.parent.name) == 1 else f"{p.parent.name}/{p.name}"] for i, p in found.items()]


def _place(key: str) -> tuple[Path, str]:
    """(worktree, "all" or "uncommitted") for <project>/<task>/<number>/<all or uncommitted>"""
    m = re.fullmatch(r"([^/]+)/([^/]+)/(\d{1,4})/(all|uncommitted)", key)
    task = T.tasks().get((m[1], m[2])) if m else None
    tree = trees(task).get(int(m[3])) if task else None
    if not tree:
        raise Problem("This worktree does not exist any more.")
    return tree, m[4]


# --------------------------------------------------------------------------- git


def _git(tree: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # GIT_DIR would name another repository
    try:
        r = subprocess.run([*GIT, "-C", str(tree), *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                           env={**env, "GIT_NO_LAZY_FETCH": "1"})
    except (subprocess.TimeoutExpired, OSError) as e:
        raise Problem(f"Git did not answer: {e}") from None
    if r.returncode:
        raise Problem(f"Git failed: {r.stderr.decode('utf-8', 'replace').strip()[-500:]}")
    return r.stdout


def _status(tree: Path) -> tuple[str, str, list[bytes]]:
    """(last commit, branch, files that Git does not track yet). The commit or the branch can be empty."""
    head, branch, new = "", "", []
    for field in _git(tree, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all", "--no-renames",
                      "--ignore-submodules=dirty").split(b"\0"):
        if field.startswith(b"# branch.oid ") and not field.endswith(b"(initial)"):
            head = field[13:].decode()
        elif field.startswith(b"# branch.head ") and not field.endswith(b"(detached)"):
            branch = _text(field[14:])
        elif field.startswith(b"? "):
            new.append(field[2:])
    return head, branch, new


def _base(tree: Path) -> tuple[str, str]:
    """(common commit with the default branch on origin, name of that branch), or empty without one"""
    for name in ("origin/main", "origin/master"):
        try:
            return _git(tree, "merge-base", "HEAD", f"refs/remotes/{name}").decode().strip(), name
        except Problem:
            continue
    return "", ""


@lru_cache(maxsize=200)
def _commit(tree: Path, commit: str) -> dict:
    short, date = _git(tree, "show", "-s", "--no-show-signature", "--format=%h%n%cI", commit).decode().split("\n")[:2]
    return {"commit": short, "date": date}


@lru_cache(maxsize=16)
def _old_lines(tree: Path, blob: str) -> list[str]:
    """The lines of a file in the base commit"""
    return _lines(_git(tree, "cat-file", "blob", blob))


def _text(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def _lines(data: bytes) -> list[str]:
    lines = _text(data).split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def _hash(*parts: bytes) -> str:
    return hashlib.sha256(b"\0".join(parts)).hexdigest()[:16]


# --------------------------------------------------------------------------- the list of changed files


def _records(out: bytes) -> tuple[list[tuple], bytes]:
    """([(old mode, new mode, old blob, kind, old name, name)], the rest) from the start of `git diff --raw -p -z`"""
    records, at = [], 0

    def field() -> bytes:
        nonlocal at
        end = out.index(b"\0", at)
        value, at = out[at:end], end + 1
        return value
    while out[at:at + 1] == b":":
        old_mode, new_mode, blob, _, kind = field()[1:].decode().split(" ")
        old_name = field()
        records.append((old_mode, new_mode, blob, kind[0], old_name, field() if kind[0] in "RC" else old_name))
    return records, out[at:].lstrip(b"\0")


def _quoted(name: bytes) -> bytes:
    """A file name as Git writes it in the first line of a patch"""
    if not re.search(rb'[\x00-\x1f\x7f"\\]', name):
        return name
    return b'"' + b"".join(ESCAPES.get(c) or (b"\\%03o" % c if c < 32 or c == 127 else bytes([c])) for c in name) + b'"'


def _tracked(tree: Path, base: str, before: dict) -> dict[str, dict]:
    """The files of `git diff`. Each line of code in it starts with a space, "+", "-" or "\\", so "diff --git" starts a new file."""
    records, rest = _records(_git(tree, *DIFF, base, "--"))
    patches, found = {}, {}
    for p in re.split(rb"^(?=diff --git )", rest, flags=re.M):
        patches.setdefault(p.partition(b"\n")[0], []).append(p)
    for old_mode, new_mode, blob, kind, old_name, name in records:
        if kind == "U":  # not merged yet; the same file has a second record with its changes
            continue
        patch = patches.get(b"diff --git " + _quoted(b"a/" + old_name) + b" " + _quoted(b"b/" + name))  # two if a file became a link
        if not patch:  # only the time of the file is new
            continue
        file, mark = _text(name), _hash(old_mode.encode(), new_mode.encode(), old_name, *patch)
        old = before.get(file)
        if old and old["hash"] == mark:
            found[file] = old
            continue
        hunks = b"".join(p[m.start():] for p in patch if (m := HUNK.search(p, _head_end(p))))
        found[file] = {
            "hash": mark, "kind": KINDS.get(kind, "changed"), "old": _text(old_name) if kind == "R" else "",
            "add": len(re.findall(rb"^\+", hunks, re.M)), "del": len(re.findall(rb"^-", hunks, re.M)), "size": len(hunks),
            "binary": any(re.search(rb"^Binary files ", p, re.M) for p in patch if not HUNK.search(p, _head_end(p))),
            "note": _note(old_mode, new_mode), "patch": patch, "blob": blob if kind in "MR" and old_mode.startswith("100") else ""}
    return found


def _head_end(patch: bytes) -> int:
    """Where the first changed lines start. A file name in the lines before them can contain "@@"."""
    m = re.search(rb"^@@ ", patch, re.M)
    return m.start() if m else len(patch)


def _note(old: str, new: str) -> str:
    if new == "120000":
        return "Link"
    if new == "160000":
        return "Another repository"
    if old == "120000" and new.startswith("100"):
        return "No longer a link"
    return {("100644", "100755"): "Now executable", ("100755", "100644"): "No longer executable"}.get((old, new), "")


def _read_new(tree: Path, name: bytes) -> tuple[bytes | None, str]:
    """(content, note) of a file that Git does not track. A link gives its target as text, as in Git, and is never followed."""
    path = tree / os.fsdecode(name)
    try:
        path.parent.resolve().relative_to(tree.resolve())  # a folder on the way can also be a link
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return os.fsencode(os.readlink(path)), "Link"
        if stat.S_ISDIR(mode):
            return None, "Another repository"
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None, ""
            data = f.read(FILE_BYTES + 1)
    except (OSError, ValueError):  # deleted since Git listed it, not readable, or outside the worktree
        return None, ""
    return (None if len(data) > FILE_BYTES or b"\0" in data[:8000] else data), ""


def _new_file(tree: Path, name: bytes, before: dict) -> dict | None:
    try:
        s = os.lstat(tree / os.fsdecode(name))
    except OSError:
        return None
    stamp = (s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino)
    old = before.get(_text(name))
    if old and old.get("stamp") == stamp:
        return old
    data, note = _read_new(tree, name)
    lines = data.count(b"\n") + (not data.endswith(b"\n")) if data else 0
    return {"hash": _hash(b"new", note.encode(), repr(stamp).encode() if data is None else data), "kind": "new", "old": "", "add": lines, "del": 0,
            "size": len(data or b""), "binary": data is None and note != "Another repository", "note": note, "path": name, "stamp": stamp, "blob": ""}


def _look(tree: Path, what: str, before: dict) -> dict:
    head, branch, new = _status(tree)
    base, name = _base(tree) if head else ("", "")
    has_all = bool(base)
    if what == "uncommitted" or not has_all:
        what, base, name = "uncommitted", head, ""
    files = _tracked(tree, base or _git(tree, "hash-object", "-t", "tree", "--stdin").decode().strip(), before)  # no commit: compare with nothing
    for n in new:
        if entry := _new_file(tree, n, before):
            files[_text(n)] = entry
    shown = [{"file": f, **{k: e[k] for k in ("hash", "kind", "old", "add", "del", "binary", "note")}} for f, e in sorted(files.items())]
    info = {"what": what, "has_all": has_all, "branch": branch, "base": {**_commit(tree, base), "name": name} if base else None,
            "size": sum(e["size"] for e in files.values()), "files": shown}
    return {"info": info, "files": files}


def _current(tree: Path, what: str) -> dict:
    """The changes, looked up at most once per second. If a check takes long, the next one is later, at most after 5 seconds."""
    key = (tree, what)
    with _lock:
        for k in [k for k, v in _saved.items() if time.monotonic() - v["at"] > KEEP_SECONDS and k != key]:
            del _saved[k]
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        old = _saved.get(key)
        start = time.monotonic()
        if old and start < old["next"]:
            return old
        found = _look(tree, what, old["files"] if old else {})
        end = time.monotonic()
        _saved[key] = {**found, "at": end, "next": end + min(5, max(0.9, 20 * (end - start)))}
        return _saved[key]


# --------------------------------------------------------------------------- for the server


def changes(key: str) -> dict:
    """{what, has_all, branch, base, size, files}, or {problem}. A file has its name, its counts and a hash, but not its lines."""
    try:
        return _current(*_place(key))["info"]
    except Problem as e:
        return {"problem": str(e), "files": []}


def _entry(key: str, file: str) -> tuple[Path, dict]:
    tree, what = _place(key)
    entry = _current(tree, what)["files"].get(file)
    if not entry:
        raise Problem("This file has no changes.")
    return tree, entry


def _hunks(patch: bytes) -> list[dict]:
    """[{old, new, lines}]: the numbers of the first line on both sides, and the lines with their first character"""
    out = []
    for line in _lines(patch[_head_end(patch):]):
        if line.startswith("@@"):
            old, old_count, new, new_count = HUNK.match(line.encode()).groups()
            out.append({"old": int(old) + (old_count == b"0"), "new": int(new) + (new_count == b"0"), "lines": []})
        else:
            out[-1]["lines"].append(line)
    return out


def file_changes(key: str, file: str) -> dict:
    """{hash, hunks, total}: the changed lines of one file, and how many lines it has in the base commit"""
    tree, entry = _entry(key, file)
    if "path" in entry:
        data, note = _read_new(tree, entry["path"])
        lines = ["+" + line for line in _lines(data or b"")]
        if data and not data.endswith(b"\n"):
            lines.append("\\ No newline at end of file")
        # if the file changed since the last check, this hash is newer than the one in the list, and the next check gives the same one
        return {"hash": entry["hash"] if data is None else _hash(b"new", note.encode(), data), "total": 0,
                "hunks": [{"old": 1, "new": 1, "lines": lines}] if lines else []}
    hunks = [h for p in entry["patch"] for h in _hunks(p)]
    return {"hash": entry["hash"], "hunks": hunks, "total": len(_old_lines(tree, entry["blob"])) if entry["blob"] and hunks else 0}


def unchanged_lines(key: str, file: str, first: int, last: int) -> dict:
    """{hash, lines}: lines between two changes, with their numbers in the base commit. They are the same on both sides."""
    tree, entry = _entry(key, file)
    if not entry["blob"]:
        raise Problem("This file has no unchanged lines.")
    return {"hash": entry["hash"], "lines": _old_lines(tree, entry["blob"])[max(first, 1) - 1:max(last, 0)]}
