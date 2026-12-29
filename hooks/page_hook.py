#!/usr/bin/env python3
"""Start and stop hook for Claude Code and Codex: connect the session to its terminal, and keep the local web page running.

  page_hook.py --tool <tool>

When a turn ends, new Markdown files are added to the page. For these files and for a long reply, the user sees one line with
the address. The agent sees nothing, and no browser window opens.
A hook must never break the session: errors go to hook-errors.log, and the exit code is 0.
"""
import argparse
import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "lib"), str(ROOT / "bin")]
import herdr as H  # noqa: E402
import tasklib as T  # noqa: E402


def message(payload: dict, tool: str) -> str:
    import page
    import pagelib as P
    import sessionlib as S
    sid, pane = payload.get("session_id", ""), os.environ.get("HERDR_PANE_ID", "")
    # A session that an agent started for itself, such as `claude -p`, has the terminal ID of that agent.
    own = os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"
    if sid and H.TARGET.match(pane) and not own:
        S.link(pane, sid, tool)
    if payload.get("hook_event_name") == "SessionStart":
        project, task = T.session_place(payload)
        if task and not own:
            S.bring_back([(project.name, task.name)], T.now())
        import cos
        cos.ensure_watch()
        return ""
    reply = payload.get("last_assistant_message") or ""
    cwd = payload.get("cwd") or os.getcwd()
    home = os.environ.get("CLAUDE_PROJECT_DIR") or cwd  # Claude's cwd can change during a session
    agent = "Claude Code" if tool == "claude" else "Codex"
    transcript = Path(payload.get("transcript_path") or "/nonexistent").expanduser()
    request, events = P.last_turn(transcript, tool) if transcript.is_file() else (None, [])
    pages = [(f.name, P.add_file(f, home, agent)) for f in P.new_files(request, events, reply, cwd)]
    if P.is_long(reply):
        pages.append(("This reply", f"?{sid}"))
    pages = [(name, pid) for name, pid in pages if pid]
    port = page.ensure_server()
    return "\n".join(f"{name}: http://127.0.0.1:{port}/{pid}" for name, pid in pages)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tool", choices=["claude", "codex"], required=True)
    a = ap.parse_args()
    try:
        text = message(json.load(sys.stdin), a.tool)
        if text:
            print(json.dumps({"systemMessage": text}, ensure_ascii=False))
    except (Exception, SystemExit):
        try:
            T.DATA.mkdir(parents=True, exist_ok=True)
            with open(T.DATA / "hook-errors.log", "a", encoding="utf-8") as f:
                f.write(f"{T.now()} page\n{traceback.format_exc()}\n")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
