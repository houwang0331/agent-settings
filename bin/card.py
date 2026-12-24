#!/usr/bin/env python3
"""Show the user a Markdown file or a card on a local web page.

  card.py show <file.md>...         put Markdown files on the page and open the page
  card.py ask [--wait <seconds>]    read a question (JSON) on stdin, show it, wait for the answer and print it
  card.py wait <id> [--wait <s>]    wait again for the answer of a card
  card.py close <id> "<reason>"     remove a card that does not need an answer any more
  card.py list                      print the open cards
  card.py open                      open the page in the browser: long replies and Markdown files
  card.py stop                      stop the server; the open cards are kept

Question: {"title": "...", "body": "Markdown", "html": "...", "images": [{"path": "/x.png", "caption": "Before"}],
           "actions": [{"id": "a", "label": "...", "detail": "...", "default": true}, {"id": "b", "label": "..."}]}
"title" and "actions" are required.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import cardlib as C  # noqa: E402
import pagelib as P  # noqa: E402
import tasklib as T  # noqa: E402

HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never send a local request to a proxy


def call(path: str, data: bytes | None = None) -> dict | None:
    """The server's answer, or None if no card server answers."""
    try:
        port = json.loads(T.read(C.CARDS / "server.json"))["port"]
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, {"X-Card-Token": C.token()})
        with HTTP.open(req, timeout=5) as r:
            return {**json.load(r), "port": port}
    except (OSError, ValueError, KeyError):
        return None


def until(test, seconds: float):
    end = time.time() + seconds
    while not (value := test()) and time.time() < end:
        time.sleep(0.1)
    return value


def ensure_server(wait_for_page=True) -> dict:
    C.prepare()
    info = call("/api/ping")
    if info and info["code"] == C.code_version():
        return info
    if info:  # the server runs older code
        call("/api/quit", b"{}")
        until(lambda: not (C.CARDS / "server.json").exists(), 5)
    with open(C.CARDS / "server.log", "w") as log:
        subprocess.Popen([sys.executable, str(C.CODE / "server.py")], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, cwd=C.CARDS)
    if not until(lambda: call("/api/ping"), 8):
        raise SystemExit("The card server did not start, so no card was shown. Ask the user in the chat instead.\n"
                         + T.read(C.CARDS / "server.log")[-1000:])
    # A page that is still open connects again within two seconds. Then a second tab is not needed.
    if wait_for_page and not os.environ.get("CARD_NO_OPEN"):
        until(lambda: (call("/api/ping") or {}).get("pages"), 2.5)
    return call("/api/ping") or {"port": 0, "pages": False}


def open_page(info: dict, path="cards", force=False) -> str:
    url = f"http://127.0.0.1:{info['port']}/{path}"
    if (force or not info["pages"]) and not os.environ.get("CARD_NO_OPEN"):
        full = f"{url}#{C.token()}"  # the part after # is never sent over the network
        if sys.platform == "darwin":
            subprocess.run(["open", full], capture_output=True)
        else:
            webbrowser.open(full)
    return url


def read_card() -> dict:
    try:
        return C.check(json.load(sys.stdin))
    except ValueError as e:
        raise SystemExit(f"The card is not valid JSON: {e}")


def agent_name() -> str:
    if os.environ.get("CLAUDECODE"):
        return "Claude Code"
    return "Codex" if any(k.startswith("CODEX_") for k in os.environ) else ""


def wait(cid: str, seconds: float) -> None:
    mark, end, touched = C.OPEN / f"{cid}.wait", time.time() + seconds, 0.0
    try:
        while True:
            card, is_open = C.load(cid)
            if not card:
                raise SystemExit(f"There is no card {cid}")
            if not is_open:
                print(C.result_line(card), flush=True)
                return
            if seconds and time.time() >= end:
                print(f"NO ANSWER YET. The card stays open. Wait again with: card.py wait {cid}")
                return
            if time.time() - touched > 1:
                mark.touch()
                touched = time.time()
            time.sleep(0.25)
    finally:
        mark.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ask", "wait"):
        s = sub.add_parser(name)
        if name == "wait":
            s.add_argument("id")
        s.add_argument("--wait", type=float, default=0, help="stop waiting after this many seconds (default: never)")
    s = sub.add_parser("close")
    s.add_argument("id")
    s.add_argument("reason")
    s = sub.add_parser("show")
    s.add_argument("files", nargs="+")
    for name in ("list", "open", "stop"):
        sub.add_parser(name)
    a = ap.parse_args()

    if a.cmd == "ask":
        card = read_card()
        info = ensure_server()  # before the card is saved, so that a failure leaves no card behind
        cid = C.create(card, os.getcwd(), agent_name())
        print(f"CARD {cid} is on {open_page(info)}", flush=True)
        wait(cid, a.wait)
    elif a.cmd == "show":
        files = [Path(f).expanduser().resolve() for f in a.files]
        for f in files:
            if f.suffix.lower() not in P.MARKDOWN or not f.is_file():
                raise SystemExit(f"{f} is not a Markdown file")
        info = ensure_server()
        ids = [P.add_file(f, os.getcwd(), agent_name(), again=True) for f in files]
        open_page(info, ids[0], force=True)
        print("\n".join(f"{f.name}: http://127.0.0.1:{info['port']}/{pid}" for f, pid in zip(files, ids)))
    elif a.cmd == "wait":
        C.prepare()
        if C.load(a.id)[1]:
            open_page(ensure_server())
        wait(a.id, a.wait)
    elif a.cmd == "close":
        C.prepare()
        C.load(a.id)  # checks the ID
        print("Closed." if C.finish(a.id, {"closed": T.one_line(a.reason)}) else f"{a.id} is not open.")
    elif a.cmd == "list":
        C.prepare()
        rows = [f"{c['id']}  {c['place']}  {'waiting' if c['waiting'] else 'no command waits'}  {c['title']}"
                for c in C.open_cards()]
        print("\n".join(rows) or "NO OPEN CARDS")
    elif a.cmd == "open":
        print(open_page(ensure_server(), "", force=True))
    elif a.cmd == "stop":
        C.prepare()
        print("Stopped." if call("/api/quit", b"{}") is not None else "The server is not running.")


if __name__ == "__main__":
    main()
