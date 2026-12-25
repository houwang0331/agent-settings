#!/usr/bin/env python3
"""The local server of the card page. `card.py` starts it; it listens only on this computer (127.0.0.1).

It stops by itself when no page is open and no card is waiting for twelve hours, so that the address of a page
in the terminal still works some time later.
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
import tasklib as T  # noqa: E402

PORT = int(os.environ.get("CARD_PORT", "8377"))
IDLE = 12 * 3600
HOLD = 20  # seconds that a request for changes stays open
STATIC = {"/": ("read.html", "text/html"), "/cards": ("page.html", "text/html"), "/sessions": ("sessions.html", "text/html"),
          **{f"/{n}": (n, "text/javascript") for n in ("common.js", "read.js", "page.js", "sessions.js", "vendor/markdown-it.min.js",
                                                       "vendor/highlight.min.js")},
          **{f"/{n}": (n, "text/css") for n in ("page.css", "read.css", "sessions.css")}}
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
    return with_version({"pages": [P.view(p) for p in P.load()], "questions": len(C.open_cards())})


def session_list() -> dict:
    return with_version({"sessions": [{**s, "place": C.place(s["cwd"])} for s in H.sessions()]})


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
        query = parse_qs(url.query)
        page = re.fullmatch(r"/p-[0-9a-f]{12}", url.path)
        if url.path in STATIC or page:
            name, kind = STATIC["/" if page else url.path]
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
            self.changes(snapshot, query.get("v", [""])[0])
        elif url.path == "/api/pages":
            self.changes(page_list, query.get("v", [""])[0])
        elif m := re.fullmatch(r"/api/pages/(p-[0-9a-f]{12})", url.path):
            self.page_text(m[1])
        elif url.path == "/api/sessions":
            self.herdr(lambda: self.changes(session_list, query.get("v", [""])[0]))
        elif m := re.fullmatch(r"/api/sessions/([^/]+)/screen", url.path):
            self.herdr(lambda: self.changes(lambda: with_version({"screen": H.screen(m[1])}), query.get("v", [""])[0]))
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

    def session_input(self, target: str, what: str):
        """Send what the user typed or pressed on the page to the session."""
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
            {"message": H.send, "type": H.type_text, "keys": H.press}[what](target, value)
            self.send(200, {})
        self.herdr(action)

    def page_text(self, pid: str):
        page = next((p for p in P.load() if p["id"] == pid), None)
        now = P.view(page) if page else {}
        text = P.text_of(page) if page else None
        if not page:
            self.send(404, {"error": "This page is no longer in the list. The 100 newest pages are kept."})
        elif text is None:
            self.send(404, {"error": f"The file does not exist any more: {page['path']}"})
        else:
            self.send(200, {**now, "text": text})

    def changes(self, make, version: str):
        """Answer when the cards or pages differ from what the browser has, or after HOLD seconds."""
        with state_lock:
            state["active"] += 1
        try:
            end = time.time() + HOLD
            now = make()
            while now["version"] == version and time.time() < end and not self.page_left():
                time.sleep(0.25)
                now = make()
            self.send(200, now)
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
        session = re.fullmatch(r"/api/sessions/([^/]+)/(message|type|keys)", self.path)
        if session:
            self.session_input(session[1], session[2])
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


def stop_when_idle(server: Server):
    start = time.time()
    while True:
        time.sleep(5)
        with state_lock:
            quiet = state["active"] == 0 and time.time() - max(state["seen"], start) > IDLE
        if quiet and not C.open_cards():
            server.shutdown()
            return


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
        threading.Thread(target=stop_when_idle, args=(server,), daemon=True).start()
        try:
            server.serve_forever(poll_interval=0.2)
        finally:
            info.unlink(missing_ok=True)
            server.server_close()


if __name__ == "__main__":
    main()
