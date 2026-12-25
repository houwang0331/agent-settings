"""Cards: files that hold one question for the user. Standard library only.

<data>/cards/
  open/<id>.json    cards the user has not answered
  open/<id>.wait    touched while a command waits for the answer
  done/<id>.json    answered or closed cards, with the result
  files/<id>/<n>    copies of the card's pictures
  server.json       port, process ID and code version of the running server
  token             the key that the page sends with each request
  pages/            Markdown files to read; see pagelib.py
  terminals.json    which session runs in which terminal; see sessionlib.py
  seen.json         which responses the user has read; see sessionlib.py
  hosts             optional: other host names that may open the page, one per line, e.g. for a phone on a private network
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

import tasklib as T

CARDS = T.DATA / "cards"
OPEN, DONE, FILES = CARDS / "open", CARDS / "done", CARDS / "files"
CODE = T.REPO / "cards"
CARD_ID = re.compile(r"c-[0-9a-f]{8}\Z")
ACTION_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\Z")
CHAT = "chat"  # the page adds this choice to every card
CHAT_LABEL = "Chat about it"
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
            ".webp": "image/webp"}
PICTURE_BYTES = 10_000_000
LIMITS = {"title": 200, "body": 20_000, "html": 200_000, "label": 80, "detail": 400}
WAIT_SECONDS = 4  # a .wait file older than this means that no command waits


def prepare() -> None:
    for d in (CARDS, OPEN, DONE, FILES):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(CARDS, 0o700)  # cards can hold private text


def token() -> str:
    f = CARDS / "token"
    with T.lock(CARDS):
        if not T.read(f):
            T.write_atomic(f, secrets.token_urlsafe(24))
    return T.read(f)


def hosts() -> set[str]:
    """The host names that the page may be opened with."""
    return {"127.0.0.1", "localhost", *T.read(CARDS / "hosts").lower().split()}


def file_key(cid: str) -> str:
    """The key in the address of a card's pictures and HTML. It opens that card's files only."""
    return hmac.new(token().encode(), cid.encode(), hashlib.sha256).hexdigest()[:32]


def code_version() -> str:
    """Changes when the server's code changes, so that a command can replace an old server."""
    h = hashlib.sha256()
    for f in (CODE / "server.py", Path(__file__), Path(__file__).with_name("pagelib.py"),
              Path(__file__).with_name("herdr.py"), Path(__file__).with_name("sessionlib.py"), Path(T.__file__)):
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


# --------------------------------------------------------------------------- checks


def _text(d: dict, key: str, where: str, required=False) -> str:
    v = d.get(key, "")
    if not isinstance(v, str):
        raise SystemExit(f"{where}: '{key}' must be text")
    if required and not v.strip():
        raise SystemExit(f"{where}: '{key}' is required")
    if len(v) > LIMITS[key]:
        raise SystemExit(f"{where}: '{key}' has {len(v)} characters; the limit is {LIMITS[key]}")
    return v.strip()


def _known(d, keys: set, where: str) -> None:
    if not isinstance(d, dict):
        raise SystemExit(f"{where} must be a JSON object")
    if set(d) - keys:
        raise SystemExit(f"{where}: unknown field {', '.join(sorted(set(d) - keys))}. Known: {', '.join(sorted(keys))}")


def check(raw) -> dict:
    """The card in its saved form. Refuses a bad card, and says what passes."""
    _known(raw, {"title", "body", "html", "images", "actions"}, "card")
    card = {"title": T.one_line(_text(raw, "title", "card", True)),
            "body": _text(raw, "body", "card"), "html": _text(raw, "html", "card"), "images": [], "actions": []}
    images, actions = raw.get("images", []), raw.get("actions", [])
    if not isinstance(images, list) or not isinstance(actions, list):
        raise SystemExit("card: 'images' and 'actions' must be lists")
    for i, im in enumerate(images, 1):
        _known(im, {"path", "caption"}, f"image {i}")
        p = Path(str(im.get("path", ""))).expanduser()
        if not p.is_absolute() or not p.is_file():
            raise SystemExit(f"image {i}: '{p}' is not an absolute path of a file")
        if p.suffix.lower() not in PICTURES:
            raise SystemExit(f"image {i}: use one of {', '.join(sorted(PICTURES))}")
        if p.stat().st_size > PICTURE_BYTES:
            raise SystemExit(f"image {i}: the limit is {PICTURE_BYTES // 1_000_000} MB")
        card["images"].append({"path": str(p), "caption": T.one_line(im.get("caption", ""))[:200]})
    for i, a in enumerate(actions, 1):
        _known(a, {"id", "label", "detail", "default"}, f"action {i}")
        if not ACTION_ID.match(str(a.get("id", ""))) or a["id"] == CHAT:
            raise SystemExit(f"action {i}: 'id' must be lowercase letters, digits, '-' or '_', and not '{CHAT}'")
        card["actions"].append({"id": a["id"], "label": T.one_line(_text(a, "label", f"action {i}", True)),
                                "detail": _text(a, "detail", f"action {i}"), "default": a.get("default") is True})
    if not 2 <= len(card["actions"]) <= 3:
        raise SystemExit(f"A card has 2 or 3 actions, and this one has {len(card['actions'])}. The page adds "
                         f"'{CHAT_LABEL}' itself.")
    if len({a["id"] for a in card["actions"]}) != len(card["actions"]):
        raise SystemExit("Each action needs its own 'id'")
    if sum(a["default"] for a in card["actions"]) != 1:
        raise SystemExit("Mark exactly one action with \"default\": true, the one that you recommend")
    return card


# --------------------------------------------------------------------------- cards


def place(cwd: str) -> str:
    project, task = T.locate(cwd)
    return f"{project.name} / {task.name}" if task else project.name if project else Path(cwd).name


def create(card: dict, cwd: str, agent: str) -> str:
    prepare()
    cid = "c-" + secrets.token_hex(4)
    for n, im in enumerate(card["images"]):
        src = Path(im.pop("path"))
        im["name"] = f"{n}{src.suffix.lower()}"
        (FILES / cid).mkdir(exist_ok=True)
        shutil.copyfile(src, FILES / cid / im["name"])  # a copy, so that a later change does not alter the card
    card.update(id=cid, place=place(cwd), cwd=cwd, agent=agent, created=T.now())
    T.write_atomic(OPEN / f"{cid}.json", json.dumps(card, ensure_ascii=False, indent=1) + "\n")
    return cid


def load(cid: str) -> tuple[dict | None, bool]:
    """(card, is it open). A card is written to done/ before it leaves open/, so done/ is correct if both exist."""
    if not CARD_ID.match(cid):
        raise SystemExit(f"'{cid}' is not a card ID")
    for folder in (DONE, OPEN, DONE):  # done/ again: the card can move between the two reads
        text = T.read(folder / f"{cid}.json")
        if text:
            return json.loads(text), folder == OPEN
    return None, False


def open_cards() -> list[dict]:
    """The oldest first."""
    out = []
    for f in OPEN.glob("c-*.json"):
        text = T.read(f)
        if text and not (DONE / f.name).exists():
            card = json.loads(text)
            card["waiting"] = is_waited(card["id"])
            out.append(card)
    return sorted(out, key=lambda c: (c["created"], c["id"]))


def is_waited(cid: str) -> bool:
    try:
        return time.time() - (OPEN / f"{cid}.wait").stat().st_mtime < WAIT_SECONDS
    except OSError:
        return False


def finish(cid: str, result: dict) -> bool:
    """Save the result and move the card to done/. False if the card is not open any more."""
    with T.lock(CARDS):
        card, is_open = load(cid)
        if not card or not is_open:
            return False
        card["result"] = {**result, "at": T.now()}
        T.write_atomic(DONE / f"{cid}.json", json.dumps(card, ensure_ascii=False, indent=1) + "\n")
        (OPEN / f"{cid}.json").unlink(missing_ok=True)
    return True


def answer(cid: str, choice: str, words: str) -> str:
    """Save what the user chose. Returns a problem, or an empty string."""
    card, is_open = load(cid)
    if not card or not is_open:
        return "This card is already answered or closed."
    labels = {a["id"]: a["label"] for a in card["actions"]}
    labels[CHAT] = CHAT_LABEL
    if choice not in labels:
        return "This card does not have that choice."
    ok = finish(cid, {"choice": choice, "label": labels[choice], "words": words.strip()})
    return "" if ok else "This card is already answered or closed."


def result_line(card: dict) -> str:
    """One line, because task.py finds the user's answers in the session history by this form."""
    r = card["result"]
    if "closed" in r:
        return f"CARD CLOSED {card['id']}: {r['closed']}"
    fields = {"question": card["title"], "choice": r["choice"], "label": r["label"], "words": r["words"]}
    return f"{T.CARD_ANSWER} {card['id']}: {json.dumps(fields, ensure_ascii=False)}"
