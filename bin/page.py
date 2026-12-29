#!/usr/bin/env python3
"""The local web page with the sessions of the agents, and with pages that they wrote for the user.

  page.py open                open the page in the browser
  page.py add <file.html>     check an HTML file, put its local pictures into it, save it as a new page, and open it
          --replace <name>    change this page instead; "Undo" brings the old version back
  page.py stop                stop the server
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
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import weblib as C  # noqa: E402
import pagelib as P  # noqa: E402
import sessionlib as S  # noqa: E402
import tasklib as T  # noqa: E402

HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never send a local request to a proxy


def call(path: str, data: bytes | None = None) -> dict | None:
    """The server's answer, or None if the server does not run."""
    try:
        port = json.loads(T.read(C.DATA / "server.json"))["port"]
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


def ensure_server() -> int:
    """Start the server if it does not run, or if it runs older code. Returns its port."""
    C.prepare()
    info = call("/api/ping")
    if info and info["code"] == C.code_version():
        return info["port"]
    if info:
        call("/api/quit", b"{}")
        until(lambda: not (C.DATA / "server.json").exists(), 5)
    with open(C.DATA / "server.log", "w") as log:
        subprocess.Popen([sys.executable, str(C.CODE / "server.py")], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, cwd=C.DATA)
    info = until(lambda: call("/api/ping"), 8)
    if not info:
        raise SystemExit("The page server did not start.\n" + T.read(C.DATA / "server.log")[-1000:])
    return info["port"]


def open_page(port: int, path="") -> str:
    url = f"http://127.0.0.1:{port}/{path}"
    if not os.environ.get("PAGE_NO_OPEN"):
        full = f"{url}#{C.token()}"  # the part after # is never sent over the network
        if sys.platform == "darwin":
            subprocess.run(["open", full], capture_output=True)
        else:
            webbrowser.open(full)
    return url


def add(source: Path, name: str) -> Path:
    try:
        if not name:
            return P.add(source, " / ".join(filter(None, S.place(os.getcwd(), S.worktree_places()))))
        path = P.find(name)
        if not path:
            raise SystemExit(f"There is no page {name}.")
        P.replace(path, source)
        return path
    except (P.Refused, OSError, UnicodeDecodeError) as e:
        raise SystemExit(f"Not saved: {e}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("open")
    new = sub.add_parser("add")
    new.add_argument("file", type=lambda f: Path(f).expanduser().resolve())
    new.add_argument("--replace", default="", metavar="NAME")
    sub.add_parser("stop")
    a = ap.parse_args()

    if a.cmd == "open":
        print(open_page(ensure_server()))
    elif a.cmd == "add":
        C.prepare()
        path = add(a.file, a.replace)
        print(f"Saved: {path}\n{open_page(ensure_server(), f'pages/{quote(path.name)}')}")
    else:
        C.prepare()
        print("Stopped." if call("/api/quit", b"{}") is not None else "The server is not running.")


if __name__ == "__main__":
    main()
