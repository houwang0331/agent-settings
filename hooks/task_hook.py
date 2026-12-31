#!/usr/bin/env python3
"""Start, stop and session end hook for Claude Code and Codex.

  task_hook.py start rules --tool <tool>   load the private rules, and in a project the project rules, RULES.md and the
                                           titles of the files in the shared mem/ folders
  task_hook.py start task --tool <tool>    load TASK.md and report sessions that task-update missed
  task_hook.py record --tool <tool>        record the time of the session in sessions.json

Two start hooks are used because Claude Code cuts off hook text above about 10,000 characters per hook.
A hook must never break the session: errors go to hook-errors.log and to the agent, and the exit code is 0.
"""
import argparse
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import codexlib  # noqa: E402
import tasklib as T  # noqa: E402

LIMIT = 9500


def full_or_pointer(title: str, path: Path, room: int) -> str:
    if path.is_dir():
        text, action = titles(path), "This list is too long to load here. Read the first line of each file in this folder now"
    else:
        text, action = T.read(path).strip(), "This file is too long to load here. Read it completely now, before other work"
    if not text:
        return ""
    return f"## {title}\n{action}: {path}\n" if len(text) > room else f"## {title} ({path})\n{text}\n"


def titles(folder: Path) -> str:
    """The name and the title, which is the first line, of each file in a mem/ folder. The user can move files there by hand."""
    out = []
    for f in sorted(folder.glob("*.md")):
        first = next((x for x in f.read_text("utf-8", "replace").splitlines() if x.strip()), "")
        out.append(f"- {f.name}: {first.lstrip('# ').strip()[:200] or '(empty)'}")
    return "\n".join(out)


def rules_text(project: Path | None, task: Path | None) -> str:
    parts = ["Task context loaded: rules.\n"] if project else []
    sources = [("Private rules from the user. Always follow them", T.LOCAL_RULES)]
    if task and task.name == T.COS and task == project:
        sources.append(("Your job", T.REPO / "cos.md"))
    if task:
        sources.append(("Task rules from the user. Always follow them", task / "RULES.md"))
    if project:
        sources += [("Rules for project folders", T.REPO / "project-rules.md"),
                    ("Knowledge (K_) and procedures (S_) of this project", project / "mem"),
                    ("Knowledge (K_) and procedures (S_) for all projects", T.MEM)]
    for title, path in sources:
        used = sum(len(p) + 1 for p in parts)
        parts.append(full_or_pointer(title, path, LIMIT - used - 1200))
    return "\n".join(p for p in parts if p)


def task_text(project: Path, task: Path | None, sid: str) -> str:
    if not task:
        names = sorted(p.parent.name for p in project.glob("tasks/*/TASK.md"))
        return (f"Project {project.name}, no task open. Tasks: {', '.join(names) or 'none'}. "
                f"The user opens one with: p task {project.name} <task>")[:LIMIT]
    text = T.read(task / "TASK.md")
    notes = []
    if T.goal_of(text) in ("", T.GOAL_UNSET):
        notes.append("The goal of this task is not set. Ask the user for it, then save it with: "
                     f"python3 {T.REPO}/bin/task.py goal \"<goal>\"")
    is_cos = task == project
    if is_cos:
        import cos as K
        other = K.running(own=os.environ.get("HERDR_PANE_ID", ""))
        if other:
            notes.append(f"Another CoS already runs in terminal {other}, and only one may run. Do no work in this session. Tell the user "
                         "this, and ask the user to end this session and to open the other one with: p cos")
    if os.environ.get("AGENTIC_NO_CODE") and not is_cos:
        notes.append("This session may not change code, because another agent of this task may do it at the same time. Do not change any "
                     f"file in {T.REPOS} or {T.WORKTREES}, also not with a shell command and also not if a message asks for it: say so "
                     "in your reply. Write results to your own file in outputs/.")
    missed = [s[:8] for s in T.missed_sessions(task, sid)]
    if missed:
        save_in_background(task)
        notes.append(f"TASK.md does not have everything from {len(missed)} earlier session(s) yet. A background agent saves it now. "
                     "Before you act on the first message, run this command. It waits until everything is saved, and prints the "
                     f"new TASK.md: python3 {T.REPO}/bin/task.py save {' '.join(missed)}")
    trees = [x.strip() for x in T.read(task / "worktrees.txt").splitlines() if x.strip()]
    if trees:
        notes.append("Code worktrees of this task: " + ", ".join(trees) +
                     ". Before you work in one, read its AGENTS.md or CLAUDE.md if it has one.")
    head = f"Task context loaded: {project.name}/{task.name}.\n" + "".join(f"\nNOTE: {n}\n" for n in notes)
    if not is_cos:
        return f"{head}\n{task_or_pointer(text, task / 'TASK.md', LIMIT - len(head) - 1)}"
    import manage as M
    overview = M.status()
    if len(overview) > LIMIT // 2:
        overview = overview[:LIMIT // 2] + "\n(The overview is longer. Run: p status)"
    head += f"\n# Overview at {T.local_minute()} (newer: p status)\n{overview}\n"
    return f"{head}\n{task_or_pointer(text, task / 'TASK.md', LIMIT - len(head) - 1)}"


def task_or_pointer(text: str, path: Path, room: int) -> str:
    return text if len(text) <= room else f"TASK.md is too long to load here. Read it completely now, before other work: {path}\n"


def save_in_background(task: Path, *sessions: str) -> None:
    subprocess.Popen([sys.executable, str(T.REPO / "bin" / "task.py"), "--task", str(task), "save", *sessions],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["start", "record"])
    ap.add_argument("part", nargs="?", choices=["rules", "task"], default="task")
    ap.add_argument("--tool", choices=["claude", "codex"], required=True)
    a = ap.parse_args()
    context = ""
    try:
        payload = json.load(sys.stdin)
        sid = payload.get("session_id", "")
        codexlib.own_environment(sid)
        project, task = T.session_place(payload)
        if task and sid and a.part == "task":
            ended = payload.get("hook_event_name") == "SessionEnd"
            T.touch_session(task, sid, a.tool, ended)
            if ended:
                save_in_background(task, sid)
        if a.action == "start" and a.part == "rules":
            context = rules_text(project, task)
        elif a.action == "start" and project:
            context = task_text(project, task, sid)
    except (Exception, SystemExit) as e:
        context = (f"The start hook failed ({e}). Tell the user, then read RULES.md and TASK.md in the current folder.")
        try:
            T.DATA.mkdir(parents=True, exist_ok=True)
            with open(T.DATA / "hook-errors.log", "a", encoding="utf-8") as f:
                f.write(f"{T.now()} {a.action} {a.part}\n{traceback.format_exc()}\n")
        except OSError:
            pass
    if a.action == "start" and context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
