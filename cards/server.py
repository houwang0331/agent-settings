#!/usr/bin/env python3
"""The local server of the card page. `card.py` starts it; it listens only on this computer (127.0.0.1).

It runs until the computer stops or `card.py stop` is used. The next hook of an agent starts it again.
"""
import fcntl
import hashlib
import hmac
import json
import os
import re
import select
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import cardlib as C  # noqa: E402
import herdr as H  # noqa: E402
import pagelib as P  # noqa: E402
import sessionlib as S  # noqa: E402
import tasklib as T  # noqa: E402

PORT = int(os.environ.get("CARD_PORT", "8377"))
HOLD = 20  # seconds that a request for changes stays open
STATIC = {"/": ("app.html", "text/html"), "/files": ("read.html", "text/html"), "/cards": ("page.html", "text/html"),
          **{f"/{n}": (n, "text/javascript") for n in ("common.js", "app.js", "read.js", "page.js", "vendor/markdown-it.min.js",
                                                       "vendor/highlight.min.js", "vendor/qrcode.js")},
          **{f"/{n}": (n, "text/css") for n in ("page.css", "app.css", "read.css")}}
PAGE_RULES = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
              "frame-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# HTML from an agent runs without the page's origin and without a network connection.
FRAME_RULES = ("sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
               "img-src data:; form-action 'none'; frame-ancestors 'self'")
FRAME = """<!doctype html><meta charset="utf-8"><style>
:root{color-scheme:light dark;overflow-y:hidden}body{margin:0;font:15px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}
</style><body>%s<script>
new ResizeObserver(()=>parent.postMessage({cardHeight:Math.ceil(document.documentElement.getBoundingClientRect().height)},"*")).observe(document.documentElement)
</script>"""

state = {"seen": 0.0, "active": 0, "code": C.code_version()}
state_lock = threading.Lock()


def snapshot() -> dict:
    cards = []
    for c in C.open_cards():
        key = C.file_key(c["id"])
        view = {k: c[k] for k in ("id", "title", "body", "actions", "place", "agent", "created", "waiting")}
        view["images"] = [{"src": f"/file/{c['id']}/{im['name']}?k={key}", "caption": im["caption"]} for im in c["images"]]
        view["frame"] = f"/frame/{c['id']}?k={key}" if c["html"] else ""
        cards.append(view)
    return with_version({"cards": cards})


def page_list() -> dict:
    return with_version({**P.listing(), "questions": len(C.open_cards())})


def session_list() -> dict:
    return with_version({**S.listing(), "questions": len(C.open_cards())})


def chat(sid: str) -> dict:
    return with_version(S.chat(sid) or {"messages": [], "left_out": 0})


def screen(pane: str) -> dict:
    try:
        return with_version({"screen": H.screen(pane)})
    except H.Problem as e:
        return with_version({"screen": "", "problem": str(e)})


def with_version(d: dict) -> dict:
    return {**d, "version": hashlib.sha256(json.dumps(d, ensure_ascii=False).encode()).hexdigest()[:16]}


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "cards", ""

    def log_message(self, *args):
        pass

    def send(self, code: int, body, kind="application/json", rules="default-src 'none'"):
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind if kind.startswith("image/") else f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", rules)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def local(self) -> bool:
        """Refuses a request that a website sent here through its own domain name."""
        port = self.server.server_address[1]
        if self.headers.get("Host", "").lower() in {f"{h}:{port}" for h in C.hosts()}:
            return True
        self.send(403, {"error": "Use the address 127.0.0.1, or add this host name to cards/hosts in the data folder."})
        return False

    def allowed(self) -> bool:
        if hmac.compare_digest(self.headers.get("X-Card-Token", "").encode(), C.token().encode()):
            return True
        self.send(403, {"error": "This page has no valid key. Run: card.py open"})
        return False

    def do_GET(self):
        if not self.local():
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query, keep_blank_values=True)
        version = query.get("v", [""])[0]
        page = re.fullmatch(r"/p-[0-9a-f]{12}", url.path)
        if url.path in STATIC or page:
            name, kind = STATIC["/files" if page else url.path]
            self.send(200, (C.CODE / name).read_bytes(), kind, PAGE_RULES)
        elif url.path.startswith(("/file/", "/frame/")):
            self.card_file(url.path, query.get("k", [""])[0])
        elif not self.allowed():
            return
        elif url.path == "/api/ping":
            with state_lock:
                pages = state["active"] > 0 or time.time() - state["seen"] < 3
            self.send(200, {"code": state["code"], "pages": pages})
        elif url.path == "/api/cards":
            self.changes(snapshot, version)
        elif url.path == "/api/pages":
            self.changes(page_list, version, 1)
        elif m := re.fullmatch(r"/api/pages/(p-[0-9a-f]{12})", url.path):
            self.page_text(m[1])
        elif url.path == "/api/watch":
            self.watch({k: v[0] for k, v in query.items()})
        elif url.path == "/api/agents":
            try:
                self.send(200, {"agents": S.agents()})
            except ValueError as e:
                self.send(409, {"error": f"The configuration has an error: {e}"})
        elif url.path == "/api/hosts":
            self.send(200, {"hosts": sorted(C.hosts() - {"127.0.0.1", "localhost"})})
        else:
            self.send(404, {"error": "Not found"})

    def herdr(self, action):
        try:
            action()
        except H.Problem as e:
            self.send(409, {"error": str(e)})

    def body(self) -> dict:
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 100_000:
            raise ValueError("The text is too long.")
        return json.loads(self.rfile.read(size))

    def terminal_input(self, pane: str, what: str):
        """Send what the user typed or pressed on the page to the terminal."""
        try:
            body = self.body()
            value = body["keys" if what == "keys" else "text"]
            parts = value if what == "keys" else [value]
            if not isinstance(parts, list) or not all(isinstance(p, str) and p.strip() for p in parts):
                raise ValueError("Bad request")
        except (ValueError, KeyError, TypeError) as e:
            self.send(400, {"error": str(e)})
            return

        def action():
            left = ""
            if what == "keys":
                S.press(pane, value, str(body.get("screen", "")))
            elif what == "type":
                H.type_text(pane, value)
            else:
                left = S.send(pane, value, body.get("force") is True)
            self.send(200, {"unfinished": left, "at": T.now()})
        self.herdr(action)

    def start_session(self):
        try:
            body = self.body()
            names = [body[k] for k in ("project", "task", "agent")]
            if not all(isinstance(n, str) for n in names):
                raise ValueError("Bad request")
        except (ValueError, KeyError, TypeError) as e:
            self.send(400, {"error": str(e)})
            return

        def action():
            pane = S.start(*names)
            self.send(200, {"pane": pane, "list": session_list()})
        self.herdr(action)

    def chat_seen(self, sid: str):
        try:
            ts = self.body()["ts"]
            if not T.ts_key(ts):
                raise ValueError("Bad request")
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.send(400, {"error": str(e)})
            return
        S.mark_seen(sid, ts)
        self.send(200, {})

    def page_text(self, pid: str):
        page = P.find(pid)
        now = P.view(page, S.worktree_places()) if page else {}
        text = P.text_of(page) if page else None
        if not page:
            self.send(404, {"error": "This file is no longer in the list. The 100 newest files outside tasks are kept."})
        elif text is None:
            self.send(404, {"error": f"The file does not exist any more: {page['path']}"})
        else:
            self.send(200, {**now, "text": text})

    def changes(self, make, version: str, pause=0.25):
        """Answer when the cards or pages differ from what the browser has, or after HOLD seconds."""
        with state_lock:
            state["active"] += 1
        try:
            end = time.time() + HOLD
            now = make()
            while now["version"] == version and time.time() < end and not self.page_left():
                time.sleep(pause)
                now = make()
            self.send(200, now)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with state_lock:
                state["active"] -= 1
                state["seen"] = time.time()

    def watch(self, q: dict):
        """The list, the open chat and the open screen, in one request, because a browser allows few at the same time.

        Answers with the parts that differ from the versions that the browser has, or with nothing after HOLD seconds.
        """
        parts = [("list", session_list, 4)]  # name, function, and how many rounds of 0.25 seconds between two checks
        if S.SESSION_ID.match(q.get("chat", "")):
            parts.append(("chat", lambda: chat(q["chat"]), 2))
        if q.get("pane"):
            parts.append(("screen", lambda: screen(q["pane"]), 1))
        with state_lock:
            state["active"] += 1
        try:
            news, n, end = {}, 0, time.time() + HOLD
            while not news and time.time() < end and not self.page_left():
                if n:
                    time.sleep(0.25)
                made = [(name, make()) for name, make, every in parts if n % every == 0]
                news = {name: value for name, value in made if value["version"] != q.get(f"{name}_v")}
                n += 1
            self.send(200, news)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with state_lock:
                state["active"] -= 1
                state["seen"] = time.time()

    def page_left(self) -> bool:
        """The page closed the connection. Then the next card must open a page again."""
        try:
            return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def card_file(self, path: str, key: str):
        m = re.fullmatch(r"/(file|frame)/(c-[0-9a-f]{8})(?:/(\d+\.[a-z]+))?", path)
        if not m or not hmac.compare_digest(key.encode(), C.file_key(m[2]).encode()):
            self.send(403, {"error": "No valid key"})
            return
        card, _ = C.load(m[2])
        if card and m[1] == "frame" and card["html"]:
            self.send(200, FRAME % card["html"], "text/html", FRAME_RULES)
        elif card and m[1] == "file" and m[3] in [im["name"] for im in card["images"]]:
            f = C.FILES / m[2] / m[3]
            self.send(200, f.read_bytes(), C.PICTURES[f.suffix])
        else:
            self.send(404, {"error": "Not found"})

    def do_POST(self):
        if not self.local() or not self.allowed():
            return
        m = re.fullmatch(r"/api/cards/(c-[0-9a-f]{8})/answer", self.path)
        seen = re.fullmatch(r"/api/pages/(p-[0-9a-f]{12})/seen/(\d{1,20})", self.path)
        terminal = re.fullmatch(r"/api/terminals/([^/]+)/(message|type|keys)", self.path)
        read = re.fullmatch(r"/api/chat/([0-9a-f-]{36})/seen", self.path)
        if terminal:
            self.terminal_input(terminal[1], terminal[2])
        elif read:
            self.chat_seen(read[1])
        elif self.path == "/api/sessions":
            self.start_session()
        elif seen:
            P.mark_seen(seen[1], seen[2])
            self.send(200, {})
        elif self.path == "/api/quit":
            self.send(200, {})
            threading.Thread(target=self.server.shutdown).start()
        elif not m:
            self.send(404, {"error": "Not found"})
        else:
            try:
                body = self.body()
                choice, words = body["choice"], body.get("words", "")
                if not isinstance(choice, str) or not isinstance(words, str):
                    raise ValueError("Bad request")
            except (ValueError, KeyError, TypeError) as e:
                self.send(400, {"error": str(e)})
                return
            problem = C.answer(m[1], choice, words)
            self.send(409 if problem else 200, {"error": problem} if problem else {})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def bind() -> Server:
    for port in ([PORT] if not PORT else range(PORT, PORT + 10)):
        try:
            return Server(("127.0.0.1", port), Handler)
        except OSError as e:
            error = e
    raise SystemExit(f"No free port from {PORT} to {PORT + 9}: {error}")


def main():
    C.prepare()
    with open(C.CARDS / ".server.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # one server at a time
        except BlockingIOError:
            return
        server = bind()
        info = C.CARDS / "server.json"
        T.write_atomic(info, json.dumps({"port": server.server_address[1], "pid": os.getpid()}))
        try:
            server.serve_forever(poll_interval=0.2)
        finally:
            info.unlink(missing_ok=True)
            server.server_close()


if __name__ == "__main__":
    main()
