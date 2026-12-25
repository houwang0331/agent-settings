"""The folder, the key and the host names of the local page. Standard library only.

<data>/cards/
  server.json       port and process ID of the running server
  token             the key that the page sends with each request
  hosts             optional: other host names that may open the page, one per line, e.g. for a phone on a private network
  pages/            Markdown files to read; see pagelib.py
  terminals.json    which session runs in which terminal; see sessionlib.py
  seen.json         which responses the user has read; see sessionlib.py
"""
from __future__ import annotations

import hashlib
import os
import secrets
from pathlib import Path

import tasklib as T

CARDS = T.DATA / "cards"
CODE = T.REPO / "cards"


def prepare() -> None:
    CARDS.mkdir(parents=True, exist_ok=True)
    os.chmod(CARDS, 0o700)  # only the user may read the key


def token() -> str:
    f = CARDS / "token"
    with T.lock(CARDS):
        if not T.read(f):
            T.write_atomic(f, secrets.token_urlsafe(24))
    return T.read(f)


def hosts() -> set[str]:
    """The host names that the page may be opened with."""
    return {"127.0.0.1", "localhost", *T.read(CARDS / "hosts").lower().split()}


def code_version() -> str:
    """Changes when the server's code changes, so that a command can replace an old server."""
    h = hashlib.sha256()
    for f in (CODE / "server.py", Path(__file__), Path(__file__).with_name("pagelib.py"),
              Path(__file__).with_name("herdr.py"), Path(__file__).with_name("sessionlib.py"), Path(T.__file__)):
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def place(cwd: str) -> str:
    project, task = T.locate(cwd)
    return f"{project.name} / {task.name}" if task else project.name if project else Path(cwd).name
