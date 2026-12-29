#!/usr/bin/env python3
"""Watches the agents of the CoS. `p cos` starts it, and only one runs. It uses no model.

Every few seconds it
  1. records which agents stopped without a normal end, for the red dot on the page and for `p status`,
  2. starts work that waits, if a place is free,
  3. replaces a session whose context is almost full, and continues in the other tool at a usage limit,
  4. starts the CoS again if it stopped without a normal end,
  5. puts a task that the user removed from the page back in its list, if a session of it runs.
It sends the CoS no answers of agents. Text that the user is typing is never touched.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import cos as K  # noqa: E402
import herdr as H  # noqa: E402
import manage as M  # noqa: E402
import sessionlib as S  # noqa: E402
import tasklib as T  # noqa: E402

ROUND = float(os.environ.get("AGENTIC_WATCH_SECONDS", "4"))
STATE = K.FOLDER / "state.json"
AGAIN = 600        # seconds before a replacement that failed is tried again
STARTING = 30      # seconds in which a new agent counts as working
RESTARTS = 3       # of the CoS in one hour
ASK = ("[from script] The context of this session is {used}% full. Ask the user in one sentence if you may save the state and continue in a "
       "new session. If the user agrees, run: p replace {id} --user-agreed")
WAIT_FOR_USER = ("[from script] This session replaces the earlier one, because its context was full. The user led that session. "
                 "Tell the user the newest state in at most 5 lines, and wait. Start no work.")
NEW_COS = "[from script] You are the new session of the CoS, because {why}. The overview is up to date. Reply only: ok."
ANSWER = "[from script] The earlier session of the CoS stopped, because {why}. It did not answer this message. Answer it now:\n"


def log(text: str) -> None:
    print(T.now(), text, flush=True)


def code_stamp() -> float:
    return max(f.stat().st_mtime for f in [*(T.REPO / "lib").glob("*.py"), Path(__file__), T.REPO / "config.toml", *T.LOCAL_CONFIG.parent.glob("config.local.toml")])


class Watch:
    def __init__(self):
        try:
            old = json.loads(T.read(STATE) or "{}")
        except ValueError:
            old = {}
        self.state = {k: old.get(k, v) for k, v in {"asked": {}, "replacing": {}, "started": {}, "alive": {}, "round": T.now(), "restarts": []}.items()}

    def store(self) -> None:
        T.write_atomic(STATE, json.dumps(self.state, indent=1, ensure_ascii=False) + "\n")

    # ---- 1. agents that stopped

    def gone(self, live: dict) -> None:
        """Agents that were there in the last round. A normal end is written by the SessionEnd hook, a crash is not.

        The time is the last round, because a new session of the task can already run now.
        """
        here = {s["session"] for s in live.values()}
        for pane, s in self.state["alive"].items():
            if not s["session"] or s["session"] in here or pane in self.state["replacing"]:
                continue
            if s["project"] != T.COS:  # S.stopped() leaves out the ones with a normal end
                S.change(S.STOPPED, lambda all_: {**all_, s["session"]: {**{k: s.get(k, "") for k in ("project", "task", "agent")}, "at": self.state["round"]}})
            elif pane not in live and not any(x["project"] == T.COS for x in live.values()) \
                    and not T.load_sessions(T.PROJECTS / T.COS).get(s["session"], {}).get("ended"):
                self.step(self.restart_cos, pane)

    def clean(self, listed: list) -> None:
        """Remove the records of agents that started or are gone, and of stopped agents whose task goes on."""
        panes = {s["pane"]: s for s in listed if s["pane"]}
        S.change(S.STARTS, lambda all_: {p: r for p, r in all_.items() if p in panes and S.not_started(panes[p])})
        open_ = {s["id"] for s in listed if s["needs"] and not s["pane"]}
        S.change(S.STOPPED, lambda all_: {k: r for k, r in all_.items() if k in open_})

    def restart_cos(self, pane: str) -> None:
        self.state["restarts"] = [t for t in self.state["restarts"] if time.time() - t < 3600]
        if len(self.state["restarts"]) < RESTARTS:
            self.state["restarts"].append(time.time())
            log("the CoS stopped and is started again")
            S.start(T.COS, T.COS, K.choose_agent(), NEW_COS.format(why="the earlier session stopped with an error"), pane=pane)

    # ---- 2. work that waits

    def places(self, sessions: list) -> int:
        self.state["started"] = {p: t for p, t in self.state["started"].items() if time.time() - t < STARTING}
        early = [s for s in sessions if s["pane"] in self.state["started"] and s["status"] in ("idle", "done", "unknown")]
        return int(T.limit("max_agents")) - K.busy(sessions) - len(early)

    def start_work(self, sessions: list) -> None:
        seen = set()
        for work in K.queue():
            place = (work["project"], work["task"])
            if self.places(sessions) < 1:
                return
            if place in seen:  # the work of one task keeps its order
                continue
            seen.add(place)
            mine = [s for s in sessions if (s["project"], s["task"]) == place]
            records = T.load_sessions(T.tasks()[place]) if place in T.tasks() else {}
            target = next((s for s in mine if s["session"] and s["session"] == work.get("session")), None) if "session" in work else None
            if "session" in work and not target:  # its session was replaced or ended
                target = next((s for s in mine if not records.get(s["session"], {}).get("no_code")), None)
            coder = next((s for s in mine if not records.get(s["session"], {}).get("no_code")), None)
            try:
                if target:
                    if target["status"] not in ("idle", "done") or S.not_started(target) or S.unfinished(target["pane"]) or (K.user_talks(target) and not work.get("agreed")):
                        continue
                    K.send(target, work["message"])
                    pane = target["pane"]
                elif coder and not work.get("no_code"):
                    continue
                else:
                    pane = S.start(*place, work.get("agent") or K.choose_agent(), work["message"], work.get("no_code", False))
            except H.Problem as e:
                if e.code == "agent_blocked":  # the work waits until the user answered
                    continue
                K.remove(work)
                S.not_given(*place, work["message"], str(e), work.get("agent") or "", work.get("no_code", False), work["id"])
                log(f"no agent could get the work in {place}: {e}")
                continue
            K.remove(work)
            self.state["started"][pane] = time.time()
            log(f"started waiting work in {place} {pane}")

    # ---- 3. replacing a session

    def replace(self, s: dict, message: str, why: str, agent="") -> None:
        self.state["replacing"][s["pane"]] = time.time()
        log(f"replace {s['project']}/{s['task']} {s['session'][:8]}: {why}")
        command = [sys.executable, str(T.REPO / "bin" / "p"), "replace", s["pane"], "--user-agreed", "--wait", "60", "--message", message]
        subprocess.Popen(command + (["--agent", agent] if agent else []), stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=sys.stderr)

    def check_context(self, s: dict) -> None:
        now = time.time()
        if s["status"] not in ("idle", "done") or S.not_started(s) or now - self.state["replacing"].get(s["pane"], 0) < AGAIN or S.unfinished(s["pane"]):
            return
        cos, talks = s["project"] == T.COS, K.user_talks(s)
        messages = S.messages(s)
        prompt = next((m for m in reversed(messages) if m["role"] == "user"), {"by": "USER", "text": ""})
        tool = M.TOOLS[s["agent"]][0]
        other = K.OTHER[tool]
        if S.stopped_by_limit(s) and other in T.agents() and not K.at_limit(other):
            why = f"{s['agent']} is at its usage limit"
            if cos:
                self.replace(s, ANSWER.format(why=why) + prompt["text"], why, other)
            elif not talks:
                self.replace(s, M.CONTINUE, why, other)
            return  # in a talk with the user, the page and `p status` show "usage limit", and the user decides
        used = M.percent(s)
        if used is None:
            return
        if cos:
            quiet = now - max((T.ts_key(m["ts"]) for m in messages if m["role"] == "user"), default=0) > T.limit("cos_quiet_hours") * 3600
            if used >= T.limit("replace_at") or (quiet and used > T.limit("cos_quiet_at")):
                self.replace(s, NEW_COS.format(why=f"the context of the earlier session was {used}% full"), f"context {used}%")
        elif used >= T.limit("replace_at"):
            if not talks:
                self.replace(s, WAIT_FOR_USER if prompt["by"] == "USER" else M.CONTINUE, f"context {used}%")
            elif s["session"] not in self.state["asked"]:
                self.state["asked"][s["session"]] = now
                H.send(s["pane"], ASK.format(used=used, id=s["session"][:8]))

    # ---- one round

    def step(self, action, value) -> None:
        """A problem with one terminal does not stop the others."""
        try:
            action(value)
        except H.Problem as e:
            log(f"{action.__name__}: {e}")

    def round(self) -> None:
        now, listing = T.now(), S.listing()
        if listing["problem"]:  # Herdr does not answer, so nothing is known about the agents
            log(listing["problem"])
            return
        sessions = [{**s, "session": S.session_id(s)} for s in listing["sessions"] if s["pane"] and s["task"] and s["agent"] in M.TOOLS]
        live = {s["pane"]: s for s in sessions}
        self.state["replacing"] = {p: t for p, t in self.state["replacing"].items() if time.time() - t < AGAIN}
        self.clean(listing["sessions"])
        S.bring_back({(s["project"], s["task"]) for s in listing["sessions"] if s["pane"]}, now)
        self.gone(live)
        for s in sessions:
            self.step(self.check_context, s)
        self.step(self.start_work, sessions)
        self.state["alive"] = {p: {k: s[k] for k in ("project", "task", "session", "pane", "agent")} for p, s in live.items()}
        self.state["round"] = now
        self.store()


def main() -> None:
    K.FOLDER.mkdir(parents=True, exist_ok=True)
    with open(K.FOLDER / "watch.lock", "w") as lock:
        for _ in range(20):  # ensure_watch() holds the lock for a moment
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.1)
        else:
            return
        os.set_inheritable(lock.fileno(), False)
        started, watch = code_stamp(), Watch()
        log("started")
        while True:
            try:
                watch.round()
            except Exception:
                log(traceback.format_exc())
            if "--once" in sys.argv:
                return
            time.sleep(ROUND)
            if code_stamp() != started:
                log("the code changed, so the script starts again")
                os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    main()
