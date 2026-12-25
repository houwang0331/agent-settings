#!/usr/bin/env python3
"""The local web page with the sessions and files of the agents.

  card.py open                open the page in the browser
  card.py show <file>...      add Markdown files or pictures to the page, and open the first one
  card.py stop                stop the server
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
    """The server's answer, or None if the server does not run."""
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


def ensure_server() -> int:
    """Start the server if it does not run, or if it runs older code. Returns its port."""
    C.prepare()
    info = call("/api/ping")
    if info and info["code"] == C.code_version():
        return info["port"]
    if info:
        call("/api/quit", b"{}")
        until(lambda: not (C.CARDS / "server.json").exists(), 5)
    with open(C.CARDS / "server.log", "w") as log:
        subprocess.Popen([sys.executable, str(C.CODE / "server.py")], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, cwd=C.CARDS)
    info = until(lambda: call("/api/ping"), 8)
    if not info:
        raise SystemExit("The page server did not start.\n" + T.read(C.CARDS / "server.log")[-1000:])
    return info["port"]


def open_page(port: int, path="") -> str:
    url = f"http://127.0.0.1:{port}/{path}"
    if not os.environ.get("CARD_NO_OPEN"):
        full = f"{url}#{C.token()}"  # the part after # is never sent over the network
        if sys.platform == "darwin":
            subprocess.run(["open", full], capture_output=True)
        else:
            webbrowser.open(full)
    return url


def agent_name() -> str:
    if os.environ.get("CLAUDECODE"):
        return "Claude Code"
    return "Codex" if any(k.startswith("CODEX_") for k in os.environ) else ""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("open")
    sub.add_parser("show").add_argument("files", nargs="+")
    sub.add_parser("stop")
    a = ap.parse_args()

    if a.cmd == "open":
        print(open_page(ensure_server()))
    elif a.cmd == "show":
        files = [Path(f).expanduser().resolve() for f in a.files]
        for f in files:
            if not P.can_show(f) or not f.is_file():
                raise SystemExit(f"{f} is not a Markdown file or a picture")
        port = ensure_server()
        ids = [P.add_file(f, os.getcwd(), agent_name(), again=True) for f in files]
        open_page(port, ids[0])
        print("\n".join(f"{f.name}: http://127.0.0.1:{port}/{pid}" for f, pid in zip(files, ids)))
    else:
        C.prepare()
        print("Stopped." if call("/api/quit", b"{}") is not None else "The server is not running.")


if __name__ == "__main__":
    main()
