"""Pages: HTML files that agents wrote for the user to read in the browser. Standard library only.

<data>/web/pages/
  <date>-<time>-<title>.html   one page; the name has the time when it was made. An HTML file with another name is also a page
  .before/<name>               the version before the last change, for "Undo"

A page has no scripts and loads nothing. `check` refuses such a file, and web/pages.js shows every page in a frame that blocks both.
"""
from __future__ import annotations

import base64
import math
import re
import time
import unicodedata
from datetime import datetime, timezone
from functools import lru_cache
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import weblib as C
import tasklib as T

PAGES = C.DATA / "pages"
BEFORE = PAGES / ".before"
MADE = re.compile(r"(\d{8}-\d{6})-")  # the start of a name that `add` gave
PAGE_BYTES = 30_000_000
LONG_ROWS, LONG_CODE, COLUMNS = 40, 10, 100  # a long reply: rows in a terminal, or lines in one code block
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
            ".svg": "image/svg+xml"}
CODE_BLOCK = re.compile(r"^\s*```[^\n]*\n(.*?)^\s*```", re.S | re.M)
IMG = re.compile(r"""(<img\b[^>]*?\ssrc\s*=\s*)("[^"]*"|'[^']*'|[^\s>"']+)""", re.I)


class Refused(ValueError):
    """The page cannot be saved. The text says what to correct."""


def rows(text: str) -> int:
    """The number of rows that the text needs in a terminal. A Chinese character is two columns wide."""
    def width(line):
        return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
    return sum(max(1, math.ceil(width(line) / COLUMNS)) for line in text.splitlines())


def is_long(text: str) -> bool:
    return rows(text) >= LONG_ROWS or any(b.count("\n") >= LONG_CODE for b in CODE_BLOCK.findall(text))


# --------------------------------------------------------------------------- reading and checking HTML


class Reader(HTMLParser):
    """Finds the title, the text, the task, and everything that does not work on a page."""
    REFUSED = {"script", "iframe", "frame", "frameset", "object", "embed", "applet", "base", "link", "form"}
    LOADS = {"src", "poster", "data", "background"}

    def __init__(self, html: str):
        super().__init__()
        self.title, self.place, self.words, self.problems = "", "", [], []
        self.has_head, self.inside, self.titles = False, "", 0
        self.feed(html)
        self.close()
        self.title, self.text = T.one_line(self.title), T.one_line(" ".join(self.words))

    def problem(self, text: str) -> None:
        if text not in self.problems:
            self.problems.append(text)

    def handle_starttag(self, tag, attrs):
        attrs = {k: v or "" for k, v in attrs}
        self.has_head |= tag == "head"
        if tag in ("style", "title"):
            self.inside = tag
            self.titles += tag == "title"
        if tag in self.REFUSED:
            self.problem(f"<{tag}> is not allowed")
        if tag == "meta":
            if "http-equiv" in attrs:
                self.problem("<meta http-equiv> is not allowed")
            if attrs.get("name") == "page-place":
                self.place = attrs.get("content", "")
        for name, value in attrs.items():
            value = value.strip()
            if name.startswith("on"):
                self.problem(f"The attribute {name} is a script")
            elif name == "srcset":
                self.problem("srcset is not allowed; use src")
            elif name in self.LOADS or (name in ("href", "xlink:href") and tag in ("image", "use", "feimage")):
                if not value.lower().startswith("data:") and not (value.startswith("#") and tag == "use"):
                    self.problem(f"<{tag} {name}> loads {value[:80]!r}; a page can load nothing")
            elif name in ("href", "xlink:href") and not re.match(r"#|https?://|mailto:", value, re.I):
                self.problem(f"The link {value[:80]!r} does not work on a page; write a path as text")
            elif name == "style":
                self.css(value)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.inside = ""

    def handle_endtag(self, tag):
        if tag == self.inside:
            self.inside = ""

    def handle_data(self, data):
        if self.inside == "style":
            self.css(data)
        elif self.inside == "title" and self.titles == 1:  # a drawing (SVG) can have its own titles
            self.title += data
        else:
            self.words.append(data)

    def css(self, text: str) -> None:
        if re.search(r"@import", text, re.I):
            self.problem("@import in a style loads a file; a page can load nothing")
        for address in re.findall(r"url\(\s*[\"']?([^)\"']*)", text, re.I):
            if not re.match(r"data:|#", address.strip(), re.I):
                self.problem(f"The style loads {address[:80]!r}; a page can load nothing")


def check(html: str) -> Reader:
    """Refuse a page that would not work in the browser or that has a script."""
    page = Reader(html)
    if not page.title:
        page.problem("The page has no <title>")
    if not page.has_head:
        page.problem("The page has no <head>")
    if len(html.encode()) > PAGE_BYTES:
        page.problem(f"The page has more than {PAGE_BYTES // 1_000_000} MB; use smaller pictures")
    if page.problems:
        raise Refused("; ".join(page.problems[:10]) + ".")
    return page


def with_pictures(html: str, folder: Path) -> str:
    """The page with the content of its local pictures in it. A relative path starts in `folder`."""
    def put(m):
        src = unescape(m[2].strip("\"'"))
        if re.match(r"[a-z][a-z0-9+.-]+:", src, re.I) or not src:  # data: stays, and `check` refuses the others
            return m[0]
        path = folder / Path(unquote(src)).expanduser()  # an absolute path replaces the folder
        kind = PICTURES.get(path.suffix.lower())
        if not kind or not path.is_file():
            raise Refused(f"There is no picture {path}.")
        return f'{m[1]}"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"'
    return IMG.sub(put, html)


# --------------------------------------------------------------------------- the folder


def find(name: str) -> Path | None:
    """The file of a page, or None. A name never leads out of the folder."""
    path = PAGES / name
    if "/" in name or "\0" in name or name.startswith(".") or path.suffix.lower() != ".html" or path.is_symlink() or not path.is_file():
        return None
    return path


def made(path: Path) -> float:
    """When the page was made: the time in its name, or the creation time of a file that `add` did not write."""
    m = MADE.match(path.name)
    try:
        if m:
            return time.mktime(time.strptime(m[1], "%Y%m%d-%H%M%S"))
    except (ValueError, OverflowError):  # digits that are not a time
        pass
    s = path.stat()
    return getattr(s, "st_birthtime", s.st_mtime)


@lru_cache(maxsize=500)
def _read(path: Path, stamp: int) -> Reader:
    """The stamp makes a new entry when the file changes."""
    return Reader(path.read_text("utf-8", errors="replace"))


def view(path: Path) -> dict:
    stamp = path.stat().st_mtime_ns
    page, at = _read(path, stamp), made(path)
    return {"name": path.name, "title": page.title or path.stem, "place": page.place, "stamp": str(stamp), "undo": (BEFORE / path.name).is_file(),
            "at": datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def listing(search="") -> list[dict]:
    """The pages that contain every word of the search, the newest first. A change of a page does not move it."""
    words, out = search.casefold().split(), []
    for name in {f.name for f in PAGES.glob("*")}:
        try:
            path = find(name)
            if path:
                v = view(path)
                text = f"{v['title']} {_read(path, int(v['stamp'])).text}".casefold() if words else ""
                if all(w in text for w in words):
                    out.append(v)
        except OSError:  # deleted at this moment
            continue
    return sorted(out, key=lambda v: (v["at"], v["name"]), reverse=True)


def prepared(source: Path, place: str) -> tuple[str, str]:
    """(title, content) of a file for a page"""
    html = with_pictures(source.read_text("utf-8"), source.parent)
    page = check(html)
    if not page.place:
        html = re.sub(r"<head\b[^>]*>", lambda m: f'{m[0]}\n<meta name="page-place" content="{escape(place)}">', html, count=1, flags=re.I)
    return page.title, html


def add(source: Path, place: str) -> Path:
    """Check a file and save it as a new page."""
    title, html = prepared(source, place)
    slug = re.sub(r"[\W_]+", "-", title.lower()).strip("-")[:60].strip("-") or "page"
    with T.lock(PAGES):
        name, n = f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}", 1
        path = PAGES / f"{name}.html"
        while path.exists():
            n += 1
            path = PAGES / f"{name}-{n}.html"
        T.write_atomic(path, html)
    return path


def change(path: Path, old: str, new: str) -> None:
    """Replace the content `old`, and keep it for `undo`."""
    check(new)
    with T.lock(PAGES):
        if read(path) != old:
            raise Refused("The page changed in the meantime. Ask again.")
        T.write_atomic(BEFORE / path.name, old)
        path.write_text(new, "utf-8", newline="")  # not a new file, because then its creation time would be lost


def replace(path: Path, source: Path) -> None:
    """Change a page to the content of a file."""
    old = read(path)
    change(path, old, prepared(source, Reader(old).place)[1])


def undo(path: Path) -> bool:
    """Bring back the version before the last change."""
    before = BEFORE / path.name
    with T.lock(PAGES):
        if not before.is_file():
            return False
        path.write_text(read(before), "utf-8", newline="")
        before.unlink()
    return True


def delete(path: Path) -> None:
    with T.lock(PAGES):
        (BEFORE / path.name).unlink(missing_ok=True)
        path.unlink(missing_ok=True)


def read(path: Path) -> str:
    """The text with its own line ends, so that a change does not touch other lines."""
    return path.read_bytes().decode("utf-8", "replace")
