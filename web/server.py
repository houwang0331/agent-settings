#!/usr/bin/env python3
"""The local server of the page. `page.py` starts it; it listens only on this computer (127.0.0.1).

It runs until the computer stops or `page.py stop` is used. The next hook of an agent starts it again.
"""
import fcntl
import hashlib
import hmac
import json
import os
import re
import select
import socket
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import weblib as C  # noqa: E402
import background as B  # noqa: E402
import difflib_page as D  # noqa: E402
import herdr as H  # noqa: E402
import pagechat  # noqa: E402
import pagelib as P  # noqa: E402
import sessionlib as S  # noqa: E402
import tasklib as T  # noqa: E402

PORT = int(os.environ.get("PAGE_PORT", "8377"))
HOLD = 20  # seconds that a request for changes stays open
STATIC = {"/": ("app.html", "text/html"), "/pages": ("pages.html", "text/html"),
          **{f"/{n}": (n, "text/javascript") for n in ("common.js", "app.js", "changes.js", "pages.js",
                                                       "vendor/markdown-it.min.js", "vendor/highlight.min.js")},
          **{f"/{n}": (n, "text/css") for n in ("page.css", "app.css", "changes.css", "pages.css")}}
PAGE_PATH = re.compile(r"/pages/[^/]+|/files|/p-[0-9a-f]{12}")  # one page; the last two are addresses of an older version
PAGE_RULES = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# The frame with a page takes over these rules, and a page has its own styles and pictures. pages.js gives the frame stricter rules.
READ_RULES = PAGE_RULES.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'").replace("img-src 'self' blob:", "img-src data:")
VERSION = C.code_version()


def page_list(search: str) -> dict:
    return with_version({"pages": P.listing(search)})


ACTIONS: dict[str, dict] = {}  # ID in the list -> {what, runs, error, pane}: sessions that the user ends or replaces on the page
ACTIONS_LOCK = threading.Lock()


def session_list() -> dict:
    found, tasks = S.listing(), T.tasks()
    trees = {k: D.tree_names(tasks[k]) for k in {(s["project"], s["task"]) for s in found["sessions"]} if k in tasks}
    with ACTIONS_LOCK:
        for s in found["sessions"]:
            action, s["trees"] = ACTIONS.get(s["id"], {}), trees.get((s["project"], s["task"]), [])
            s["action"], s["problem"] = action["what"] if action.get("runs") else "", action.get("error", "")
        # where the session that replaces another one runs
        return with_version({**found, "next": {key: a["pane"] for key, a in ACTIONS.items() if a.get("pane")}})


def end_or_replace(key: str, what: str) -> None:
    """Runs `p end` or `p replace` for the user. It is a program of its own, so a restart of this server does not stop it."""
    env = {k: v for k, v in os.environ.items() if k not in ("HERDR_PANE_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "AGENTIC_NO_CODE")}
    r = subprocess.run([sys.executable, str(T.REPO / "bin" / "p"), what, key, "--user-agreed", "--stop"], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL, start_new_session=True)
    pane = re.search(r"The new session is in terminal (\S+)", r.stdout)
    with ACTIONS_LOCK:
        ACTIONS[key] = {"what": what, "error": (r.stderr or r.stdout).strip()[-800:] if r.returncode else "", "pane": pane[1] if pane else ""}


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
    server_version, sys_version = "page", ""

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

    def allowed(self, data=True) -> bool:
        """This computer needs the key. Another device needs the user's login, which `tailscale serve` adds to each request.

        data=False is for the files of the page itself, which have nothing private.
        """
        host, port = self.headers.get("Host", "").lower(), self.server.server_address[1]
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            error = self.device_problem(host, data)
        elif not data or hmac.compare_digest(self.headers.get("X-Card-Token", "").encode(), C.token().encode()):
            error = ""
        else:
            error = "This page has no valid key. Run: page.py open"
        if error:
            self.send(403, {"error": error})
        return not error

    def device_problem(self, host: str, data: bool) -> str:
        """Why a request with another host name than this computer's own is refused, or nothing."""
        login = C.tailscale_login()
        if not login:
            return "Use the address 127.0.0.1."
        if host.partition(":")[0] not in C.hosts():  # a website can point its own domain name to this computer
            return "Add this host name to web/hosts in the data folder."
        if self.headers.get("Tailscale-User-Login", "").lower() != login:
            return "This Tailscale login may not open the page."
        # Tailscale also adds the login to a request that another website sends from the user's phone. A browser lets such a
        # website send X-Page only after this server agrees, which it never does, and names the website in Origin.
        origin = self.headers.get("Origin")
        if data and (self.headers.get("X-Page") != "1" or (origin is not None and urlsplit(origin).netloc.lower() != host)):
            return "Another website sent this request."
        return ""

    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query, keep_blank_values=True)
        version = query.get("v", [""])[0]
        page = PAGE_PATH.fullmatch(url.path)
        static = page or url.path in STATIC
        if not self.allowed(data=not static):
            return
        if static:
            name, kind = STATIC["/pages" if page else url.path]
            self.send(200, (C.CODE / name).read_bytes(), kind, READ_RULES if name == "pages.html" else PAGE_RULES)
        elif url.path == "/api/ping":
            self.send(200, {"code": VERSION})
        elif url.path == "/api/pages":
            self.changes(lambda: page_list(query.get("q", [""])[0]), version)
        elif m := re.fullmatch(r"/api/pages/([^/]+)", url.path):
            if path := self.page(m[1]):
                self.send(200, {**P.view(path), "html": P.read(path)})
        elif url.path.startswith("/api/images/"):
            found = C.image(url.path.removeprefix("/api/images/"))
            self.send(200, *found) if found else self.send(404, {"error": "This image is deleted."})
        elif url.path == "/api/watch":
            self.watch({k: v[0] for k, v in query.items()})
        elif url.path == "/api/diff/file":
            self.diff(lambda key, file: D.file_changes(key, file), query, "diff", "file")
        elif url.path == "/api/diff/lines":
            self.diff(lambda key, file, first, last: D.unchanged_lines(key, file, int(first), int(last)), query, "diff", "file", "first", "last")
        elif url.path == "/api/agents":
            try:
                self.send(200, {"agents": S.agents()})
            except ValueError as e:
                self.send(409, {"error": f"The configuration has an error: {e}"})
        else:
            self.send(404, {"error": "Not found"})

    def diff(self, action, query: dict, *names: str):
        try:
            self.send(200, action(*(query[n][0] for n in names)))
        except (KeyError, ValueError):
            self.send(400, {"error": "Bad request"})
        except D.Problem as e:
            self.send(404, {"error": str(e)})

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

    def save_image(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= C.IMAGE_BYTES:
            self.send(400, {"error": f"An image can have at most {C.IMAGE_BYTES // 1_000_000} MB."})
            return
        try:
            self.send(200, C.save_image(self.rfile.read(size)))
        except ValueError as e:
            self.send(400, {"error": str(e)})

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
            left, at = "", T.now()  # the time before the sending, because the agent can log the message before this function continues
            if what == "keys":
                S.press(pane, value, str(body.get("screen", "")))
            elif what == "type":
                H.type_text(pane, value)
            else:
                left = S.send(pane, value, body.get("force") is True)
                if not left and S.SESSION_ID.match(str(body.get("session", ""))):
                    S.remember(body["session"], value, at)
            self.send(200, {"unfinished": left, "at": at})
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

    def remove_task(self):
        try:
            body = self.body()
            names = [body[k] for k in ("project", "task")]
            if not all(isinstance(n, str) for n in names):
                raise ValueError("Bad request")
        except (ValueError, KeyError, TypeError) as e:
            self.send(400, {"error": str(e)})
            return

        def action():
            S.remove_task(*names)
            self.send(200, {"list": session_list()})
        self.herdr(action)

    def manage(self, key: str, what: str):
        s = next((s for s in session_list()["sessions"] if s["id"] == key and s["managed"]), None)
        with ACTIONS_LOCK:
            if not s or ACTIONS.get(key, {}).get("runs"):
                self.send(409, {"error": "This session is already being ended or replaced." if s else "This session is not open any more."})
                return
            ACTIONS[key] = {"what": what, "runs": True}
        threading.Thread(target=end_or_replace, args=(key, what)).start()
        self.send(200, {"list": session_list()})

    def page(self, name: str):
        """The file of this page. Sends an error if there is none."""
        path = P.find(unquote(name))
        if not path:
            self.send(404, {"error": "This page does not exist."})
        return path

    def ask(self, path: Path):
        """A question about a page. The browser sends the earlier part of the conversation, because nothing of it is saved."""
        try:
            body = self.body()
            question, quote, history = body["question"], body.get("quote", ""), body.get("history", [])
            texts = [question, quote, *(h[k] for h in history for k in ("question", "quote", "answer"))]
            if not all(isinstance(t, str) for t in texts) or not question.strip():
                raise ValueError("Bad request")
        except (ValueError, KeyError, TypeError) as e:
            self.send(400, {"error": str(e)})
            return
        try:
            answer = pagechat.ask(path, question.strip(), quote.strip(), history, self.page_left)
            self.send(200, answer)
        except (B.Failed, P.Refused, OSError) as e:
            self.send(409, {"error": f"No answer: {e}"})

    def changes(self, make, version: str):
        """Answer when the files differ from what the browser has, or after HOLD seconds."""
        try:
            end = time.time() + HOLD
            now = make()
            while now["version"] == version and time.time() < end and not self.page_left():
                time.sleep(1)
                now = make()
            self.send(200, now)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def watch(self, q: dict):
        """The list, the open chat, the open screen and the changed files, in one request, because a browser allows few at the same time.

        Answers with the parts that differ from the versions that the browser has, or with nothing after HOLD seconds.
        """
        parts = [("list", session_list, 4)]  # name, function, and how many rounds of 0.25 seconds between two checks
        if S.SESSION_ID.match(q.get("chat", "")):
            parts.append(("chat", lambda: chat(q["chat"]), 2))
        if q.get("pane"):
            parts.append(("screen", lambda: screen(q["pane"]), 1))
        if q.get("diff"):
            parts.append(("diff", lambda: with_version(D.changes(q["diff"])), 4))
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

    def page_left(self) -> bool:
        """The page closed the connection."""
        try:
            return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def do_POST(self):
        if not self.allowed():
            return
        page = re.fullmatch(r"/api/pages/([^/]+)/(ask|undo|delete)", self.path)
        terminal = re.fullmatch(r"/api/terminals/([^/]+)/(message|type|keys)", self.path)
        manage = re.fullmatch(r"/api/sessions/([\w:-]{4,60})/(end|replace)", self.path)
        if terminal:
            self.terminal_input(terminal[1], terminal[2])
        elif manage:
            self.manage(manage[1], manage[2])
        elif self.path == "/api/images":
            self.save_image()
        elif self.path == "/api/sessions":
            self.start_session()
        elif self.path == "/api/tasks/remove":
            self.remove_task()
        elif page:
            path = self.page(page[1])
            if path and page[2] == "ask":
                self.ask(path)
            elif path:
                (P.undo if page[2] == "undo" else P.delete)(path)
                self.send(200, {})
        elif self.path == "/api/quit":
            self.send(200, {})
            threading.Thread(target=self.server.shutdown).start()
        else:
            self.send(404, {"error": "Not found"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        """HTTPServer.server_bind() also looks up the name of the address, which can take 35 seconds."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def delete_images() -> None:
    while True:
        C.delete_old_images()
        time.sleep(1800)


def bind() -> Server:
    for port in ([PORT] if not PORT else range(PORT, PORT + 10)):
        try:
            return Server(("127.0.0.1", port), Handler)
        except OSError as e:
            error = e
    raise SystemExit(f"No free port from {PORT} to {PORT + 9}: {error}")


def main():
    C.prepare()
    with open(C.DATA / ".server.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # one server at a time
        except BlockingIOError:
            return
        server = bind()
        info = C.DATA / "server.json"
        T.write_atomic(info, json.dumps({"port": server.server_address[1], "pid": os.getpid()}))
        threading.Thread(target=delete_images, daemon=True).start()
        try:
            server.serve_forever(poll_interval=0.2)
        finally:
            info.unlink(missing_ok=True)
            server.server_close()


if __name__ == "__main__":
    main()
