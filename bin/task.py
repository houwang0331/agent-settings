#!/usr/bin/env python3
"""The file work behind the task-update, task-rules and to-knowledge-skill skills.

Run it inside a task folder, or give --task <folder>.
  pending                      save the history, then print the next batch of events not yet processed
  apply                        read {"entries": [...]} on stdin, append them, and mark the batch as processed
  goal <text>                  set the goal of a task that has none
  rule <scope> <text>          append a rule; scope is task, project, global (public) or local (private)
  candidates                   print the candidates that have no result yet
  knowledge <scope> <title>    save a fact from stdin; scope is project or shared
  mark <id> <result>           append the result of a candidate, such as "rejected" or "saved: <path>"
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import tasklib as T  # noqa: E402

BATCH_CHARS = 20000  # below the size at which the agents cut off command output
EVENT_CHARS = 12000


def where(a, need_task=True):
    project, task = T.locate(a.task or os.getcwd())
    if not project or (need_task and not task):
        raise SystemExit("Not in a task folder. Open the task with `p task [project] <task>`, or give --task <folder>.")
    return project, task


def save_history() -> None:
    env = {**os.environ, "SESSION_HISTORY_ROOT": str(T.HISTORY)}
    r = subprocess.run([sys.executable, str(T.REPO / "session-history" / "save_sessions.py"), "all"],
                       capture_output=True, text=True, env=env)
    if r.returncode:
        raise SystemExit("Could not save the session history, so nothing was processed:\n" + r.stderr[-1500:])


def task_sessions(task: Path) -> dict:
    """Recorded sessions, plus sessions that ran in this folder while the hook was not running."""
    data, files = T.load_sessions(task), T.history_files()
    for sid, f in files.items():
        if sid not in data and T.locate(T.session_cwd(f) or "/")[1] == task:
            data[sid] = {"tool": f.stem.split("-", 1)[0], "start": "", "end": "", "processed_until": ""}
    for sid, rec in data.items():
        if sid in files and not (rec["start"] and rec["end"]):
            times = [e["ts"] for e in T.iter_events(files[sid]) if e["ts"]]
            if times:
                rec["start"], rec["end"] = rec["start"] or times[0], rec["end"] or times[-1]
    return data


def show(e: dict, path: Path) -> str:
    text = e["input"].get("text", "") if e["kind"] == "prompt" else e["output"]
    if len(text) > EVENT_CHARS:
        half = EVENT_CHARS // 2
        text = f"{text[:half]}\n[... {len(text) - EVENT_CHARS} characters left out; full text in {path} ...]\n{text[-half:]}"
    return f"[{e['ts']}] {'USER' if e['kind'] == 'prompt' else 'AGENT'}: {text}\n"


def cmd_pending(a):
    _, task = where(a)
    save_history()
    old = json.loads(T.read(task / T.BATCH_FILE) or "{}")
    cutoff = old.get("cutoff") or T.now()  # events written during this run belong to the next run
    with T.lock(task):
        data = task_sessions(task)
        T.store_sessions(task, data)
    files, size, marks, out, more = T.history_files(), 0, {}, [], False
    for sid, rec in sorted(data.items(), key=lambda x: x[1]["start"]):
        if sid not in files or more:
            continue
        done, last, printed = T.ts_key(rec["processed_until"]), None, False
        for e in T.iter_events(files[sid]):
            k = T.ts_key(e["ts"])
            if e["kind"] not in ("prompt", "reply") or k <= done or k > T.ts_key(cutoff):
                continue
            text = show(e, files[sid])
            # Never split events with the same time: the saved time could not tell them apart.
            if size and size + len(text) > BATCH_CHARS and k != T.ts_key(last or ""):
                more = True
                break
            if not printed:
                out.append(f"=== session {sid} ({rec['tool']}) ===\n")
                printed = True
            out.append(text)
            size += len(text)
            last = e["ts"]
        if last:
            marks[sid] = last
    if not marks:
        (task / T.BATCH_FILE).unlink(missing_ok=True)
        print("NOTHING NEW: every session of this task is processed.")
        return
    T.write_atomic(task / T.BATCH_FILE, json.dumps({"cutoff": cutoff, "marks": marks, "more": more}))
    print("".join(out))
    print("--- END OF BATCH. " + ("More batches follow after `apply`." if more else "This is the last batch."))


def cmd_apply(a):
    project, task = where(a)
    batch = json.loads(T.read(task / T.BATCH_FILE) or "{}")
    if not batch.get("marks"):
        raise SystemExit("No batch is open. Run `pending` first.")
    items = json.load(sys.stdin).get("entries", [])
    for e in items:  # check everything before writing anything
        if e.get("type") not in ("D", "S", "K", "P") or not T.one_line(e.get("text", "")):
            raise SystemExit(f"Bad entry, nothing was written: {json.dumps(e)}")
        if e.get("session") and not any(s.startswith(e["session"]) for s in batch["marks"]):
            raise SystemExit(f"Session {e['session']} is not in this batch, nothing was written")
        if e.get("replaces") and (e["type"] != "D" or e["replaces"] not in
                                  {x["id"] for x in T.entries(T.read(task / "TASK.md"))}):
            raise SystemExit(f"Cannot replace {e['replaces']}, nothing was written")
    with T.lock(task):
        for e in items:
            f = task / ("TASK.md" if e["type"] in "DS" else "candidates.md")
            T.append_entry(f, e["type"], e["text"], e.get("ts", ""), e.get("session", ""), e.get("replaces", ""))
        # The times move forward last: a failure above can repeat events, but never skip them.
        data = T.load_sessions(task)
        for sid, ts in batch["marks"].items():
            data[sid]["processed_until"] = ts
        T.store_sessions(task, data)
        if batch["more"]:
            T.write_atomic(task / T.BATCH_FILE, json.dumps({"cutoff": batch["cutoff"]}))
        else:
            (task / T.BATCH_FILE).unlink()
    r = T.commit(project, [task / n for n in ("TASK.md", "candidates.md", "sessions.json")], f"Update task {task.name}")
    print(f"{len(items)} entries added; {r}.")
    print("MORE: run `pending` again." if batch["more"] else "DONE: every session is processed.")


def cmd_goal(a):
    project, task = where(a)
    with T.lock(task):
        text = T.read(task / "TASK.md")
        if T.goal_of(text) != T.GOAL_UNSET:
            raise SystemExit("The goal is already set. Record a change of goal as a decision.")
        T.write_atomic(task / "TASK.md", text.replace(T.GOAL_UNSET, T.one_line(a.text), 1))
    print("Goal set; " + T.commit(project, [task / "TASK.md"], f"Set goal of task {task.name}"))


def cmd_rule(a):
    if a.scope == "local":
        old = T.read(T.LOCAL_RULES).rstrip("\n") or "# Private rules"
        n = max([int(x) for x in re.findall(r"^(\d+)\. ", old, re.M)], default=0) + 1
        T.write_atomic(T.LOCAL_RULES, f"{old}\n{n}. {T.one_line(a.text)}\n")
        print(f"Rule added to {T.LOCAL_RULES}. Git ignores this file. New sessions load it.")
        return
    if a.scope == "global":
        path = T.REPO / "global" / "AGENTS.md"
        body = T.read(path).rstrip("\n")
        if "\n# User rules\n" not in body:
            body += "\n\n# User rules"
        section = body.split("\n# User rules", 1)[1]
        n = max([int(x) for x in re.findall(r"^(\d+)\. ", section, re.M)], default=0) + 1
        T.write_atomic(path, f"{body}\n{n}. {T.one_line(a.text)}\n")
        print(f"Rule added to {path}. It is NOT committed. This file is public.")
        return
    project, task = where(a, need_task=a.scope == "task")
    if a.scope == "project":
        path = project / "AGENTS.md"
        if "\n## Rules" not in T.read(path):
            T.write_atomic(path, T.read(path).rstrip("\n") + "\n\n## Rules\n")
    else:
        path = task / "RULES.md"
    with T.lock(path.parent):
        eid = T.append_entry(path, "R", a.text, replaces=a.replaces)
    print(f"{eid} added to {path}; " + T.commit(project, [path], f"Add rule {eid}"))


def open_candidates(text: str) -> list[str]:
    done = set(re.findall(r"^  - ([KP]\d+) result ", text, re.M))
    return [e["line"] for e in T.entries(text) if e["id"] not in done]


def cmd_candidates(a):
    _, task = where(a)
    print("\n".join(open_candidates(T.read(task / "candidates.md"))) or "NO CANDIDATES without a result.")


def cmd_mark(a):
    project, task = where(a)
    f = task / "candidates.md"
    with T.lock(task):
        text = T.read(f)
        if not any(line.startswith(f"- {a.id} |") for line in open_candidates(text)):
            raise SystemExit(f"{a.id} does not exist or already has a result")
        T.write_atomic(f, f"{text.rstrip()}\n  - {a.id} result | {T.local_minute()} | {T.one_line(a.result)}\n")
    print(f"{a.id} marked; " + T.commit(project, [f], f"Mark candidate {a.id}"))


def cmd_knowledge(a):
    project, _ = where(a, need_task=False)
    folder = project / "knowledge" if a.scope == "project" else T.KNOWLEDGE
    title, body = T.one_line(a.title), sys.stdin.read().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
    if not slug or not body:
        raise SystemExit("A title and a text on stdin are required")
    folder.mkdir(parents=True, exist_ok=True)
    f, index = folder / f"{slug}.md", folder / "index.md"
    with T.lock(folder):
        if f.exists():
            raise SystemExit(f"{f} already exists. Edit that file instead.")
        T.write_atomic(f, f"# {title}\n\n{body}\n\nSaved: {T.local_minute()}\n")
        T.write_atomic(index, (T.read(index).rstrip() or "# Knowledge") + f"\n- [{title}]({f.name})\n")
    r = T.commit(project, [f, index], f"Add knowledge {slug}") if a.scope == "project" else "not in a git repository"
    print(f"Saved {f}; {r}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", help="task folder (default: the current folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    sub.add_parser("apply")
    sub.add_parser("goal").add_argument("text")
    s = sub.add_parser("rule")
    s.add_argument("scope", choices=["task", "project", "global", "local"])
    s.add_argument("text")
    s.add_argument("--replaces", default="", help="id of the rule that this one replaces")
    sub.add_parser("candidates")
    s = sub.add_parser("knowledge")
    s.add_argument("scope", choices=["project", "shared"])
    s.add_argument("title")
    s = sub.add_parser("mark")
    s.add_argument("id")
    s.add_argument("result")
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
