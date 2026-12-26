"use strict";
// The session page: a list of projects, tasks and sessions, and the chat or the terminal screen of one session.

const STATES = { working: "Working", idle: "Idle", done: "Done", blocked: "Waiting for you", unknown: "Running", ended: "Ended" };
const KEYS = [["1"], ["2"], ["3"], ["4"], ["↑", "up"], ["↓", "down"], ["←", "left"], ["→", "right"], ["Space", "space"], ["Tab", "tab"],
  ["Enter", "enter"], ["Esc", "esc"]];
const idInAddress = () => decodeURIComponent(location.search.slice(1));
let list = { sessions: [], tasks: [], problem: "", version: "" };
let chat = null; // {messages, left_out, version} of the open session
let screen = null; // {screen, version} of the open terminal
let openId = idInAddress();
let view = ""; // "chat" or "terminal" if the user chose one, otherwise the page chooses
let panel = ""; // "phone" or "start" while the page shows how to connect a phone or start a session
let request = new AbortController();
let drawnChat = new Map(); // message -> its element, so that an open part or a selection stays when a message is added
const drafts = new Map(); // the words typed for each session
const sent = new Map(); // messages that are sent, but not in the history yet, for each session

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const COS = "cos"; // the project, the task and the address of the agent that manages all tasks
const cos = () => list.sessions.find((s) => s.project === COS && s.pane); // the page follows it when its session is replaced
const open = () => (openId === COS && cos()) || list.sessions.find((s) => s.id === openId || (s.pane && s.pane === openId)); // the ID changes when a new session answers first
const shownView = (s) => (!s?.pane ? "chat" : !s.session ? "terminal" : view || (s.status === "blocked" ? "terminal" : "chat"));

// ---------------------------------------------------------------- the list

function link(s) {
  const state = s.needs && s.status !== "blocked" ? "New response" : STATES[s.status] || s.status;
  return row(`/?${s.id}`, s === open(), () => go(s.id),
    el("b", {}, s.needs ? dot("Needs you") : "", s.title), el("small", {}, `${s.agent} · ${state}`));
}

function drawList() {
  const running = list.sessions.filter((s) => s.pane); // sorted by their start, the newest first
  const all = running.filter((s) => s.project !== COS);
  const boss = cos();
  $("cos").replaceChildren(row(`/?${COS}`, openId === COS || (boss && boss === open()), () => (boss ? go(COS) : startForm(COS, COS)),
    el("b", {}, boss?.needs ? dot("Needs you") : "", "CoS"),
    el("small", {}, boss ? `Manages your tasks · ${boss.agent} · ${boss.needs && boss.status !== "blocked" ? "New response" : STATES[boss.status] || boss.status}` : "Not running. Start it here.")));
  drawTree("", all, list.tasks.filter(([project]) => project !== COS), link, (project, task) => el("button", { type: "button", className: "start", title: "Start a session",
    ariaLabel: `Start a session in ${task}`, onclick: () => startForm(project, task) }, "+"));
  $("problem").hidden = !list.problem;
  $("problem").textContent = `The page cannot see the running sessions. ${list.problem}`;
  const needs = running.filter((s) => s.needs).length;
  document.title = `${needs ? `(${needs}) ` : ""}${open()?.title || "Sessions"}`;
}

// ---------------------------------------------------------------- the open session

function drawSession() {
  const s = open();
  const now = shownView(s);
  document.body.classList.toggle("open", Boolean(openId || panel));
  $("session").hidden = !s;
  $("stage").hidden = Boolean(s);
  if (panel) return;
  if (!s) {
    $("stage").replaceChildren(el("p", { className: "empty" }, !list.version ? "" : openId ? "This session is no longer in the list." : "Choose a session from the list."),
      openId ? el("p", { className: "empty" }, el("button", { type: "button", onclick: () => go("") }, "All sessions")) : "");
    return;
  }
  $("title").textContent = s.project === COS ? "CoS" : s.title;
  $("state").textContent = STATES[s.status] || s.status;
  $("state").className = s.status === "blocked" ? "waiting" : "";
  $("where").textContent = ` · ${s.project === COS ? "Manages your tasks" : [s.project, s.task].filter(Boolean).join(" / ") || "Other"} · ${s.agent}`;
  $("views").hidden = !(s.pane && s.session);
  $("to-chat").setAttribute("aria-pressed", now === "chat");
  $("to-terminal").setAttribute("aria-pressed", now === "terminal");
  $("chat").hidden = now !== "chat";
  $("terminal").hidden = now !== "terminal";
  $("type").hidden = $("wrap-label").hidden = now !== "terminal";
  $("write").hidden = !s.pane;
  if ($("comments").dataset.session !== s.session) drawComments(s);
  $("comments").hidden = !commentsOf(s).length;
  labelSend(s);
  if (now === "chat") drawChat(s);
}

function bubble(text, note = "") {
  return el("div", { className: "mine" }, text, note ? el("small", {}, note) : "");
}

/** A message that the CoS or a script sent to the agent. It is closed, because the user did not write it. */
function fromOther(m) {
  const text = m.text.replace(/^\s*\[from \w+\]\s*/, "");
  return el("details", { className: "other" }, el("summary", {}, `${m.by === "COS" ? "From the CoS" : "From a script"}: ${text.split("\n")[0].slice(0, 90)}`),
    markdown(text).body);
}

/** Makes a link of each \`project/task\` that has a session. */
function linkTasks(body) {
  for (const code of body.querySelectorAll(":not(pre) > code")) {
    const s = list.sessions.find((x) => x.pane && x.task && `${x.project}/${x.task}` === code.textContent);
    if (s) code.replaceWith(row(`/?${s.id}`, false, () => go(s.id), code.textContent));
  }
  return body;
}

function response(m) {
  const copyAll = el("button", { type: "button", onclick: () => copy(m.text, copyAll) }, "Copy");
  return el("article", { className: "card" }, el("p", { className: "meta" }, el("span", {}, time(m.ts)), copyAll),
    m.earlier.length ? el("details", {}, el("summary", {}, `${m.earlier.length} earlier message${m.earlier.length === 1 ? "" : "s"} of this turn`),
      ...m.earlier.map((t) => markdown(t).body)) : "", linkTasks(markdown(m.text).body));
}

/** Gives the box these children, and leaves the ones that it has in their place. Moving one would remove the user's text selection. */
function update(box, parts) {
  for (const old of [...box.children]) {
    if (parts.includes(old)) continue;
    const same = parts.findIndex((p) => !p.isConnected && p.outerHTML === old.outerHTML);
    if (same < 0) old.remove();
    else parts[same] = old;
  }
  let at = box.firstChild;
  for (const p of parts) {
    if (p === at) at = at.nextSibling;
    else box.insertBefore(p, at);
  }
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
    drawnChat.set(key, old.get(key) || (m.role !== "user" ? response(m) : m.by === "COS" || m.by === "SCRIPT" ? fromOther(m) : bubble(m.text)));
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
  update(box, parts.filter(Boolean));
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
  panel = "";
  chat = screen = null;
  drawnChat = new Map();
  $("message").value = drafts.get(id) || "";
  $("chat").replaceChildren();
  $("screen").textContent = "";
  $("notice").hidden = $("comment").hidden = true;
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

// ---------------------------------------------------------------- comments on parts of a response

const commentsKey = (s) => `comments:${s.session}`;
/** The comments that are not sent: [{quote, text}]. The browser keeps them when the page is closed. */
const commentsOf = (s) => (s?.pane && s.session && shownView(s) === "chat" ? JSON.parse(localStorage.getItem(commentsKey(s)) || "[]") : []);

function saveComments(s, comments) {
  if (comments.length) localStorage.setItem(commentsKey(s), JSON.stringify(comments));
  else localStorage.removeItem(commentsKey(s));
}

function labelSend(s) {
  const n = commentsOf(s).length;
  $("send").textContent = n ? `Send ${n} comment${n === 1 ? "" : "s"}` : "Send";
}

function drawComments(s) {
  const change = (i, action) => {
    const all = commentsOf(s);
    action(all, i);
    saveComments(s, all);
  };
  const all = commentsOf(s);
  $("comments").dataset.session = shownView(s) === "chat" ? s.session : ""; // the terminal view shows no comments, so draw them again later
  $("comments").replaceChildren(...all.map((c, i) => el("div", { className: "comment" },
    el("blockquote", {}, c.quote),
    el("button", { type: "button", ariaLabel: `Remove comment ${i + 1}`, onclick: () => { change(i, (a) => a.splice(i, 1)); drawComments(s); drawSession(); } }, "Remove"),
    el("textarea", { rows: 1, value: c.text, placeholder: "Your comment", ariaLabel: `Comment ${i + 1}`, onkeydown: sendKey,
      oninput: (e) => change(i, (a) => { a[i].text = e.target.value; }) }))));
}

/** The selected text, if it starts in a response. */
function selectedText() {
  const selection = getSelection();
  const start = selection.rangeCount && !selection.isCollapsed ? selection.getRangeAt(0).startContainer : null;
  const s = open();
  return start && s?.pane && (start.closest ? start : start.parentElement).closest("#chat .card .body") ? selection.toString().trim() : "";
}

let quote = "";
let hideTimer = 0;
document.addEventListener("selectionchange", () => {
  clearTimeout(hideTimer);
  const text = selectedText();
  if (!text) { // a phone removes the selection before the button gets the tap
    hideTimer = setTimeout(() => { $("comment").hidden = true; }, 300);
    return;
  }
  quote = text;
  const button = $("comment");
  button.hidden = false;
  const box = getSelection().getRangeAt(0).getBoundingClientRect();
  const area = $("chat").getBoundingClientRect(); // a phone shows the button in a fixed place, so these values are not used there
  button.style.left = `${Math.max(area.left, Math.min(box.left, area.right - button.offsetWidth - 16))}px`;
  button.style.top = `${Math.max(area.top, Math.min(box.bottom + 6, area.bottom - button.offsetHeight - 6))}px`;
});

function addComment() {
  const s = open();
  $("comment").hidden = true;
  if (!s || !quote) return;
  saveComments(s, [...commentsOf(s), { quote, text: "" }]);
  quote = "";
  getSelection().removeAllRanges();
  drawComments(s);
  drawSession();
  const fields = $("comments").querySelectorAll("textarea");
  fields[fields.length - 1].focus();
}

/** One message with every comment under its text, and then the words of the message field. */
function withComments(comments, text) {
  if (!comments.length) return text;
  const short = (q) => (q.length > 700 ? `${q.slice(0, 400)} […] ${q.slice(-250)}` : q).replace(/\n{2,}/g, "\n").replace(/^/gm, "> ");
  const parts = comments.map((c, i) => `${i + 1}. About this text:\n${short(c.quote)}\n${c.text.trim()}`);
  return ["My comments on your response:", ...parts, text.trim()].filter(Boolean).join("\n\n");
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
  const comments = commentsOf(s);
  const text = withComments(comments, $("message").value);
  $("notice").hidden = true;
  if (!s || !text.trim()) return;
  const empty = comments.findIndex((c) => !c.text.trim());
  if (empty >= 0) {
    say("Write something in every comment, or remove the comment.", 5000);
    $("comments").querySelectorAll("textarea")[empty].focus();
    return;
  }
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
  if (comments.length) saveComments(s, commentsOf(s).slice(comments.length));
  if (what === "message") sent.set(s.pane, [...(sent.get(s.pane) || []), { text, at: answer.at }]);
  if (open()?.pane === s.pane) $("message").value = "";
  else drafts.delete(s.id);
  delete $("comments").dataset.session;
  drawSession();
  if (!$("chat").hidden) $("chat").scrollTop = $("chat").scrollHeight;
}

const sendKey = (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); send("message"); } };

// ---------------------------------------------------------------- starting a session

async function startForm(project, task) {
  go("");
  panel = "start";
  document.body.classList.add("open");
  const r = await api("/api/agents");
  const { agents = [], error } = await r.json();
  if (panel !== "start") return;
  const problem = el("pre", { className: "warn", role: "alert", hidden: !error }, error || "");
  const buttons = agents.map((a) => el("button", { type: "button", className: "agent", onclick: () => start(a) }, el("b", {}, a.title), el("small", {}, a.detail)));
  const cancel = el("button", { type: "button", onclick: () => go("") }, "Cancel");
  const card = el("div", { className: "card" }, el("h1", {}, "Start a session"), el("p", {}, project === COS ? "The CoS manages all your tasks" : `${project} / ${task}`), ...buttons, problem, cancel);
  $("stage").replaceChildren(card);

  async function start(agent) {
    buttons.forEach((b) => { b.disabled = true; });
    problem.hidden = true;
    say(`Starting ${agent.title}…`);
    let answer;
    try {
      const r = await api("/api/sessions", { method: "POST", body: JSON.stringify({ project, task, agent: agent.name }) });
      answer = await r.json();
    } catch {
      answer = { error: "The page server did not answer. Look at the list before you try again." };
    }
    say("");
    if (answer.list) list = answer.list;
    if (!card.isConnected) drawList(); // the user opened something else
    else if (answer.error) {
      problem.textContent = answer.error;
      problem.hidden = false;
      buttons.forEach((b) => { b.disabled = false; });
    } else go(project === COS ? COS : answer.pane);
  }
}

// ---------------------------------------------------------------- a phone

async function connectPhone() {
  go("");
  panel = "phone";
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
        const before = open()?.session;
        list = news.list;
        if (before && open()?.session !== before && openId === COS) { // a new session of the CoS starts with an empty chat
          chat = screen = null;
          drawnChat = new Map();
          $("chat").replaceChildren();
        }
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
$("message").onkeydown = sendKey;
$("comment").onpointerdown = (e) => e.preventDefault(); // keep the selection
$("comment").onclick = addComment;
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
