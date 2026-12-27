"""The folder, the key and the host names of the local page, and the images that the user sends. Standard library only.

<data>/cards/
  server.json       port and process ID of the running server
  token             the key that the page sends with each request
  hosts             the names of this computer in Tailscale, one per line; used only with `tailscale_login` in the configuration
  pages/            Markdown files to read; see pagelib.py
  terminals.json    which session runs in which terminal; see sessionlib.py
<data>/images/      images that the user sent to an agent, deleted after 1 day
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import time
from pathlib import Path

import tasklib as T

DATA = T.DATA / "cards"
CODE = T.REPO / "web"


def prepare() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)  # only the user may read the key


def token() -> str:
    f = DATA / "token"
    with T.lock(DATA):
        if not T.read(f):
            T.write_atomic(f, secrets.token_urlsafe(24))
    return T.read(f)


def hosts() -> set[str]:
    """The names that another device may open the page with."""
    return set(T.read(DATA / "hosts").lower().split())


def tailscale_login() -> str:
    """The Tailscale login that may open the page from another device, or nothing: then only this computer can open it."""
    try:
        login = T.config().get("tailscale_login")
    except ValueError:  # a mistake in the configuration never opens the page to other devices
        return ""
    return login.strip().lower() if isinstance(login, str) else ""


# --------------------------------------------------------------------------- images that the user sends to an agent


IMAGES = T.DATA / "images"
IMAGE_NAME = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}\.(png|jpg)")
IMAGE_KINDS = {"png": (b"\x89PNG\r\n\x1a\n", "image/png"), "jpg": (b"\xff\xd8\xff", "image/jpeg")}
IMAGE_BYTES, IMAGE_SECONDS = 15_000_000, 24 * 3600


def save_image(data: bytes) -> dict:
    """Save an image, so that an agent can open it by its path. A terminal takes only text."""
    kind = next((k for k, (start, _) in IMAGE_KINDS.items() if data.startswith(start)), "")
    if not kind:
        raise ValueError("This file is not a PNG or JPEG image.")
    delete_old_images()
    IMAGES.mkdir(parents=True, exist_ok=True)
    os.chmod(IMAGES, 0o700)
    path = IMAGES / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}.{kind}"
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
    return {"name": path.name, "path": str(path)}


def image(name: str) -> tuple[bytes, str] | None:
    """(content, type), or None if there is no such image"""
    m = IMAGE_NAME.fullmatch(name)
    try:
        return ((IMAGES / name).read_bytes(), IMAGE_KINDS[m[1]][1]) if m else None
    except OSError:
        return None


def delete_old_images() -> None:
    for f in IMAGES.glob("*"):
        try:
            if IMAGE_NAME.fullmatch(f.name) and time.time() - f.lstat().st_mtime > IMAGE_SECONDS:
                f.unlink()
        except FileNotFoundError:  # another request deleted it
            pass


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
