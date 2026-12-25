"use strict";
// The session page: a list of projects, tasks and sessions, and the chat or the terminal screen of one session.

const STATES = { working: "Working", idle: "Idle", done: "Done", blocked: "Waiting for you", unknown: "Running", ended: "Ended" };
const KEYS = [["1"], ["2"], ["3"], ["4"], ["↑", "up"], ["↓", "down"], ["←", "left"], ["→", "right"], ["Space", "space"], ["Tab", "tab"],
  ["Enter", "enter"], ["Esc", "esc"]];
const idInAddress = () => decodeURIComponent(location.search.slice(1));
let list = { sessions: [], tasks: [], problem: "", questions: 0, version: "" };
let chat = null; // {messages, left_out, version} of the open session
let screen = null; // {screen, version} of the open terminal
let openId = idInAddress();
let view = ""; // "chat" or "terminal" if the user chose one, otherwise the page chooses
let phone = false; // the page shows how to connect a phone
let request = new AbortController();
let drawnChat = new Map(); // message -> its element, so that an open part or a selection stays when a message is added
const drafts = new Map(); // the words typed for each session
const sent = new Map(); // messages that are sent, but not in the history yet, for each session

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const open = () => list.sessions.find((s) => s.id === openId || (s.pane && s.pane === openId)); // the ID changes when a new session answers first
const shownView = (s) => (!s?.pane ? "chat" : !s.session ? "terminal" : view || (s.status === "blocked" ? "terminal" : "chat"));
const time = (iso) => {
  const d = new Date(iso);
  const t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${t}`;
};

// ---------------------------------------------------------------- the list

function link(s, withPlace = false) {
  const place = withPlace && (s.task || s.project) ? `${s.project}${s.task ? ` / ${s.task}` : ""} · ` : "";
  const state = s.needs && s.status !== "blocked" ? "New response" : s.status === "ended" ? time(s.at) : STATES[s.status] || s.status;
  return el("a", { href: `/?${s.id}`, className: s.unread && s.pane ? "unread" : "", ...(s === open() ? { "aria-current": "page" } : {}),
    onclick: (e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); go(s.id); } } },
  el("b", {}, s.title), el("small", {}, `${place}${s.agent} · `, el("span", { className: s.needs ? "waiting" : "" }, state)));
}

/** A part that the user can open and close. The page remembers the choice. */
function fold(name, title, isOpen, ...children) {
  const key = `fold:${name}`;
  const saved = localStorage.getItem(key);
  const box = el("details", { open: saved === null ? isOpen : saved === "1" }, el("summary", {}, title), ...children);
  box.addEventListener("toggle", () => localStorage.setItem(key, box.open ? "1" : "0"));
  return box;
}

function group(name, sessions) {
  const live = sessions.filter((s) => s.pane);
  const ended = sessions.filter((s) => !s.pane);
  return [...live.map((s) => link(s)), ended.length ? fold(`${name}:ended`, `${ended.length} ended`, false, ...ended.map((s) => link(s))) : ""];
}

function drawList() {
  const needs = list.sessions.filter((s) => s.needs);
  const newest = (p) => list.sessions.findIndex((s) => s.project === p); // the sessions are sorted, the newest first
  const order = (a, b) => (newest(a) < 0) - (newest(b) < 0) || newest(a) - newest(b) || a.localeCompare(b);
  const projects = [...new Set([...list.sessions.map((s) => s.project), ...list.tasks.map(([p]) => p)])].filter(Boolean).sort(order);
  const other = list.sessions.filter((s) => !s.project);
  const top = $("side").scrollTop;
  $("list").replaceChildren(
    needs.length ? el("h2", { className: "waiting" }, `Needs you (${needs.length})`) : "", ...needs.map((s) => link(s, true)),
    needs.length ? el("h2", {}, "All sessions") : "",
    ...projects.map((p) => {
      const mine = list.sessions.filter((s) => s.project === p);
      const tasks = [...new Set([...mine.map((s) => s.task), ...list.tasks.filter(([x]) => x === p).map(([, t]) => t)])].filter(Boolean);
      return fold(p, p, true, ...group(p, mine.filter((s) => !s.task)),
        ...tasks.flatMap((t) => [el("h3", {}, t), ...group(`${p}/${t}`, mine.filter((s) => s.task === t))]));
    }),
    other.length ? fold("other", "Other", true, ...group("other", other)) : "");
  $("side").scrollTop = top;
  $("problem").hidden = !list.problem;
  $("problem").textContent = `The page cannot see the running sessions. ${list.problem}`;
  $("questions").hidden = !list.questions;
  $("questions").textContent = `${list.questions} question${list.questions === 1 ? "" : "s"}`;
  document.title = `${needs.length ? `(${needs.length}) ` : ""}${open()?.title || "Sessions"}`;
}

// ---------------------------------------------------------------- the open session

function drawSession() {
  const s = open();
  const now = shownView(s);
  document.body.classList.toggle("open", Boolean(openId));
  $("session").hidden = !s;
  $("stage").hidden = Boolean(s);
  if (phone) return;
  if (!s) {
    $("stage").replaceChildren(el("p", { className: "empty" }, !list.version ? "" : openId ? "This session is no longer in the list." : "Choose a session from the list."),
      openId ? el("p", { className: "empty" }, el("button", { type: "button", onclick: () => go("") }, "All sessions")) : "");
    return;
  }
  $("title").textContent = s.title;
  $("state").textContent = STATES[s.status] || s.status;
  $("state").className = s.status === "blocked" ? "waiting" : "";
  $("where").textContent = ` · ${[s.project, s.task].filter(Boolean).join(" / ") || "Other"} · ${s.agent}`;
  $("views").hidden = !(s.pane && s.session);
  $("to-chat").setAttribute("aria-pressed", now === "chat");
  $("to-terminal").setAttribute("aria-pressed", now === "terminal");
  $("chat").hidden = now !== "chat";
  $("terminal").hidden = now !== "terminal";
  $("type").hidden = $("wrap-label").hidden = now !== "terminal";
  $("write").hidden = !s.pane;
  if (now === "chat") drawChat(s);
}

function bubble(text, note = "") {
  return el("div", { className: "mine" }, text, note ? el("small", {}, note) : "");
}

function response(m) {
  const copyAll = el("button", { type: "button", onclick: () => copy(m.text, copyAll) }, "Copy");
  return el("article", { className: "card" }, el("p", { className: "meta" }, el("span", {}, time(m.ts)), copyAll),
    m.earlier.length ? el("details", {}, el("summary", {}, `${m.earlier.length} earlier message${m.earlier.length === 1 ? "" : "s"} of this turn`),
      ...m.earlier.map((t) => markdown(t).body)) : "", markdown(m.text).body);
}

function drawChat(s) {
  const box = $("chat");
  if (!chat) {
    box.replaceChildren();
    return;
  }
  const first = !box.childElementCount;
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const old = drawnChat;
  drawnChat = new Map();
  for (const m of chat.messages) {
    const key = `${m.role} ${m.ts} ${m.text.length}`;
    drawnChat.set(key, old.get(key) || (m.role === "user" ? bubble(m.text) : response(m)));
  }
  const last = chat.messages.at(-1);
  const waiting = (sent.get(s.pane) || []).filter((m) => !last || Date.parse(m.at) > Date.parse(last.ts));
  sent.set(s.pane, waiting);
  const parts = [chat.left_out ? el("p", { className: "note" }, `${chat.left_out} older messages are not shown.`) : "", ...drawnChat.values(),
    ...waiting.map((m) => bubble(m.text, "Sent")),
    s.status === "ended" ? el("p", { className: "note" }, "This session does not run in Herdr now, so you can only read it.") : "",
    s.status === "working" ? el("p", { className: "note" }, "The agent works. Its response appears here when it is finished.") : "",
    s.status === "blocked" ? el("p", { className: "note waiting" }, "The agent waits for you. Open the terminal view to answer.") : ""];
  const changed = [...drawnChat.keys()].at(-1) !== [...old.keys()].at(-1);
  box.replaceChildren(...parts.filter(Boolean));
  if (first || (changed && atEnd)) { // show a new response from its start
    const newest = [...drawnChat.values()].at(-1);
    if (last?.role === "agent") box.scrollTop = newest.offsetTop - box.offsetTop - 8;
    else box.scrollTop = box.scrollHeight;
  } else if (atEnd) box.scrollTop = box.scrollHeight;
  markRead(s);
}

function markRead(s) {
  const last = chat?.messages.at(-1);
  if (!s.unread || last?.role !== "agent" || document.hidden || shownView(s) !== "chat") return;
  s.unread = false;
  api(`/api/chat/${s.session}/seen`, { method: "POST", body: JSON.stringify({ ts: last.ts }) });
}

/** Long lines wrap and stay under the start of their own text, and separator lines are cut. */
function drawScreen() {
  const box = $("screen");
  const atEnd = !box.textContent || box.scrollHeight - box.scrollTop - box.clientHeight < 40; // do not move the text while the user reads
  const wrap = $("wrap").checked;
  const text = screen?.problem || screen?.screen || "";
  box.classList.toggle("wrapped", wrap);
  if (!wrap) box.textContent = text;
  else {
    box.replaceChildren(...text.split("\n").map((line) => {
      if (/^\s{30,}/.test(line)) line = line.trimStart(); // text at the right side of a wide terminal
      const row = el("div", { className: /^\s*[─━═╌╍┄┅-]{20,}\s*$/.test(line) ? "rule" : "" }, line || " ");
      const indent = line.match(/^\s*(?:[❯›⏺●⎿✻•-]\s+)?(?:\d+\.\s+)?/)[0].length;
      row.style.paddingLeft = `${indent}ch`;
      row.style.textIndent = `-${indent}ch`;
      return row;
    }));
  }
  if (atEnd) box.scrollTop = box.scrollHeight;
}

function go(id, keep = false) {
  drafts.set(openId, $("message").value);
  openId = id;
  view = "";
  phone = false;
  chat = screen = null;
  drawnChat = new Map();
  $("message").value = drafts.get(id) || "";
  $("chat").replaceChildren();
  $("screen").textContent = "";
  $("notice").hidden = true;
  if (!keep) history.pushState(null, "", id ? `/?${id}` : "/");
  drawList();
  drawSession();
  request.abort();
}

function choose(name) {
  view = name;
  $("screen").textContent = "";
  screen = null;
  drawSession();
  request.abort();
}

// ---------------------------------------------------------------- input

async function act(what, body) {
  const s = open();
  const buttons = [...$("session").querySelectorAll("#keys button, #write button, #notice button")];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const r = await api(`/api/terminals/${s.pane}/${what}`, { method: "POST", body: JSON.stringify(body) });
    const answer = await r.json();
    if (!r.ok) throw new Error(answer.error);
    say("");
    return answer;
  } catch (e) {
    say(e.message, 8000);
    return null;
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

async function send(what, force = false) {
  const s = open();
  const text = $("message").value;
  $("notice").hidden = true;
  if (!s || !text.trim()) return;
  const answer = await act(what, { text, force });
  if (!answer) return;
  if (answer.unfinished) {
    if (open() !== s && open()?.pane !== s.pane) return;
    $("notice").replaceChildren(`Not sent yet. The terminal's input field, or an open menu, already shows: “${answer.unfinished.slice(0, 200)}”`, el("br"),
      el("button", { type: "button", onclick: () => send(what, true) }, "Send anyway, after that text"),
      el("button", { type: "button", onclick: () => { $("notice").hidden = true; choose("terminal"); } }, "Look at the terminal"));
    $("notice").hidden = false;
    return;
  }
  if (what === "message") sent.set(s.pane, [...(sent.get(s.pane) || []), { text, at: answer.at }]);
  if (open()?.pane === s.pane) $("message").value = "";
  else drafts.delete(s.id);
  drawSession();
  if (!$("chat").hidden) $("chat").scrollTop = $("chat").scrollHeight;
}

// ---------------------------------------------------------------- a phone

async function connectPhone() {
  go("");
  phone = true;
  const { hosts } = await (await api("/api/hosts")).json();
  const names = hosts.filter((h) => /[a-z].*\./i.test(h)); // a phone knows the full name
  if (!names.length) {
    $("stage").replaceChildren(el("div", { className: "card" }, el("h1", {}, "Connect a phone"),
      el("p", {}, "The page has no name yet that a phone can open. Write the Tailscale name of this computer in the file cards/hosts in the data folder.")));
    return;
  }
  const address = `http://${names[0]}:${location.port}/`;
  const qr = qrcode(0, "M");
  qr.addData(`${address}#${localStorage.getItem(KEY)}`);
  qr.make();
  const n = qr.getModuleCount();
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  let d = "";
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (qr.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
  path.setAttribute("d", d);
  svg.setAttribute("viewBox", `0 0 ${n} ${n}`);
  svg.setAttribute("class", "qr");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "QR code with the address and the key of this page");
  svg.append(path);
  $("stage").replaceChildren(el("div", { className: "card" }, el("h1", {}, "Connect a phone"),
    el("p", {}, "Scan this code with the camera of your phone. You do this once for each phone."), svg,
    el("p", {}, `It opens ${address}`),
    el("p", { className: "warn" }, "The code contains the key of this page. Anyone who scans it and can reach this computer can control your agents."),
    el("p", {}, "If the phone cannot open it, check that Tailscale is on, and run this on the computer:"),
    markdown(`\`\`\`bash\ntailscale serve --bg --tcp ${location.port} tcp://127.0.0.1:${location.port}\n\`\`\``).body));
}

// ---------------------------------------------------------------- changes from the server

async function listen() {
  let lost = false;
  for (;;) {
    request = new AbortController();
    const { signal } = request;
    const s = open();
    const now = shownView(s);
    const q = new URLSearchParams({ list_v: list.version });
    if (s?.session) q.set("chat", s.session), q.set("chat_v", chat?.version || "");
    if (s?.pane && now === "terminal") q.set("pane", s.pane), q.set("screen_v", screen?.version || "");
    try {
      const r = await fetch(`/api/watch?${q}`, { signal, headers: { "X-Card-Token": localStorage.getItem(KEY) || "" } });
      if (r.status === 403) {
        document.body.classList.add("open");
        askForKey();
        return;
      }
      if (!r.ok) throw new Error("server error");
      const news = await r.json();
      if (signal.aborted) continue;
      if (lost) say("");
      lost = false;
      if (news.chat) chat = news.chat;
      if (news.screen) screen = news.screen;
      if (news.list) {
        list = news.list;
        drawList();
      }
      if (news.list || news.chat) drawSession();
      if (news.screen) drawScreen();
    } catch {
      if (signal.aborted) continue;
      if (!lost) say("The page server is not running. It starts again when an agent finishes a turn.");
      lost = true;
      await wait(1500);
    }
  }
}

$("keys").append(...KEYS.map(([label, key = label]) =>
  el("button", { type: "button", onclick: () => act("keys", { keys: [key], screen: screen?.screen || "" }) }, label)));
$("send").onclick = () => send("message");
$("type").onclick = () => send("type");
$("message").onkeydown = (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); send("message"); } };
$("wrap").checked = matchMedia("(max-width: 860px)").matches;
$("wrap").onchange = () => { drawScreen(); $("screen").scrollTop = $("screen").scrollHeight; };
$("to-chat").onclick = () => choose("chat");
$("to-terminal").onclick = () => choose("terminal");
$("back").onclick = () => go("");
$("phone").onclick = connectPhone;
addEventListener("popstate", () => go(idInAddress(), true));
document.addEventListener("visibilitychange", () => { const s = open(); if (s && !document.hidden) markRead(s); });

drawSession();
listen();
