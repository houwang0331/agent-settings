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
let view = ""; // "chat", "terminal" or "changes" if the user chose one, otherwise the page chooses
let panel = ""; // "start" while the page shows how to start a session
let replaced = ""; // the session that the user replaces, so that the page opens the new one
let request = new AbortController();
let drawnChat = new Map(); // message -> its element, so that an open part or a selection stays when a message is added
const drafts = new Map(); // the words typed for each session

const images = new Map(); // images that are not sent yet, for each session: [{path, address}]
let uploads = 0; // images on their way to the server

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const COS = "cos"; // the project, the task and the address of the agent that manages all tasks
const cos = () => list.sessions.find((s) => s.project === COS && s.pane); // the page follows it when its session is replaced
const open = () => (openId === COS && cos()) || list.sessions.find((s) => s.id === openId || (s.pane && s.pane === openId)); // the ID changes when a new session answers first
function shownView(s) {
  if (view === "changes" && hasChanges(s)) return "changes";
  if (!s?.pane) return "chat";
  if (!s.session) return "terminal";
  return (view !== "changes" && view) || (s.status === "blocked" ? "terminal" : "chat");
}

// ---------------------------------------------------------------- the list

/** The words for a session that needs the user are the same as in \`p status\`. */
const stateOf = (s) => (s.action ? (s.action === "end" ? "Saving and ending" : "Saving and replacing") : s.needs ? s.needs[0].toUpperCase() + s.needs.slice(1) : STATES[s.status] || s.status);

function link(s) {
  return row(`/?${s.id}`, s === open(), () => go(s.id),
    el("b", {}, s.needs ? dot("Needs you") : "", s.title), el("small", {}, [s.agent, stateOf(s)].filter(Boolean).join(" · ")));
}

/** The buttons of a task. "−" is there only if no session of the task runs or needs the user. "+" stays in the same place. */
function taskButtons(project, task) {
  const canRemove = !list.problem && !list.sessions.some((s) => (s.pane || s.needs) && s.project === project && s.task === task);
  return el("span", { className: "actions" },
    canRemove ? el("button", { type: "button", className: "start", title: "Remove from this list", ariaLabel: `Remove ${task} from this list`,
      onclick: (e) => removeTask(project, task, e.currentTarget) }, "−") : "",
    el("button", { type: "button", className: "start", title: "Start a session", ariaLabel: `Start a session in ${task}`, onclick: () => startForm(project, task) }, "+"));
}

let removedAt = 0;
/** Takes a task out of the list until a session of it starts. The server keeps this, so it is the same on each device. */
async function removeTask(project, task, button) {
  if (Date.now() - removedAt < 700) return; // the second tap of a double tap: the next task is now in this place
  button.disabled = true;
  let error = "The page server did not answer.";
  try {
    const r = await api("/api/tasks/remove", { method: "POST", body: JSON.stringify({ project, task }) });
    const answer = await r.json();
    error = answer.error || "";
    if (answer.list) list = answer.list;
  } catch { /* the error is already set */ }
  removedAt = Date.now();
  button.disabled = false;
  drawList();
  if (error) { // a phone shows only the list now, so the error is there
    $("problem").textContent = error;
    $("problem").hidden = false;
  }
}

function drawList() {
  const running = list.sessions.filter((s) => s.pane || s.needs); // also agents that stopped; sorted by their start, the newest first
  const all = running.filter((s) => s.project !== COS);
  const boss = cos();
  $("cos").replaceChildren(row(`/?${COS}`, openId === COS || (boss && boss === open()), () => (boss ? go(COS) : startForm(COS, COS)),
    el("b", {}, boss?.needs ? dot("Needs you") : "", "CoS"),
    el("small", {}, boss ? `Manages your tasks · ${boss.agent} · ${stateOf(boss)}` : "Not running. Start it here.")));
  drawTree(all, list.tasks.filter(([project]) => project !== COS), link, taskButtons);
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
  $("state").textContent = stateOf(s);
  $("state").className = s.needs && s.needs !== "waits for your reply" ? "waiting" : "";
  $("where").textContent = ` · ${s.project === COS ? "Manages your tasks" : [s.project, s.task].filter(Boolean).join(" / ") || "Other"} · ${s.agent}`;
  $("to-chat").hidden = !s.session;
  $("to-terminal").hidden = !s.pane;
  $("to-changes").hidden = !hasChanges(s);
  $("views").hidden = $("views").querySelectorAll("button:not([hidden])").length < 2;
  for (const name of ["chat", "terminal", "changes"]) {
    $(`to-${name}`).setAttribute("aria-pressed", now === name);
    $(name).hidden = now !== name;
  }
  $("type").hidden = $("wrap-label").hidden = now !== "terminal";
  $("write").hidden = !s.pane && !s.managed;
  $("message").hidden = $("send").hidden = $("image").hidden = !s.pane;
  $("end").hidden = $("replace").hidden = !s.managed || Boolean(s.action);
  $("failed").hidden = !s.problem;
  $("failed").textContent = s.problem;
  if ($("comments").dataset.session !== s.session) drawComments(s);
  $("comments").hidden = now !== "chat" || !commentsOf(s).length; // in "Changes", a comment is under its line
  labelSend(s);
  $("message").placeholder = "Message";
  if (now === "chat") drawChat(s);
  if (now === "changes") drawChanges(s);
}

/** A message of the user. An image is a line with its path, because a terminal takes only text. */
function bubble(text, note = "") {
  const found = [];
  const words = text.replace(/^Image: .*\/images\/(\d{8}-\d{6}-[0-9a-f]{6}\.(?:png|jpg))$/gm, (_, name) => { found.push(name); return ""; }).trim();
  return el("div", { className: "mine" }, words, ...found.map(sentImage), note ? el("small", {}, note) : "");
}

function sentImage(name) {
  const place = el("span", {}, "[Image]");
  api(`/api/images/${name}`).then(async (r) => {
    if (!r.ok) {
      place.textContent = "[Image, deleted after 1 day]";
      return;
    }
    const address = URL.createObjectURL(await r.blob());
    place.replaceWith(el("img", { alt: "Image", src: address, onload: () => URL.revokeObjectURL(address) }));
  }).catch(() => {}); // the server does not run, and the page says so
  return place;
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

/** Gives the four key words of a report a color, and starts each on a new line. Only a word at the start of a part: after a line break or the end of a sentence. */
function markReport(body) {
  for (const word of body.querySelectorAll("p > strong, li > strong")) {
    const name = word.textContent.match(/^(Changed|Tested|Not tested|You decide)(:?)$/);
    if (!name || !(name[2] || word.nextSibling?.textContent.startsWith(":")) || word.closest("blockquote")) continue;
    const before = document.createRange();
    before.setStart(word.parentElement, 0);
    before.setEndBefore(word);
    const text = before.toString();
    if (text.trim() && word.previousSibling.nodeName !== "BR" && !/(\n|[.!?]["'”’)]*\s)\s*$/.test(text)) continue;
    word.className = name[1] === "You decide" ? "part decide" : "part";
    if (text.trim()) word.before(el("span", { className: "gap" }));
  }
  return body;
}

function response(m) {
  const copyAll = el("button", { type: "button", onclick: () => copy(m.text, copyAll) }, "Copy");
  return el("article", { className: "card" }, el("p", { className: "meta" }, el("span", {}, time(m.ts)), copyAll),
    m.earlier.length ? el("details", {}, el("summary", {}, `${m.earlier.length} earlier message${m.earlier.length === 1 ? "" : "s"} of this turn`),
      ...m.earlier.map((t) => markReport(markdown(t).body))) : "", linkTasks(markReport(markdown(m.text).body)));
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

/** The answers to choose from: the last list of the response, if it ends with "Chat about it". */
function answersOf(card) {
  const list = [...card.querySelectorAll(":scope > .body ol")].at(-1);
  return list?.children.length > 1 && /^chat about it\W*$/i.test(list.lastElementChild.textContent.trim()) ? list : null;
}

/** Shows the answers of this list as buttons in its place. The message field is the last answer, "Chat about it". Without a list, the old buttons become a list again. */
function drawAnswers(list) {
  const old = $("chat").querySelector(".answers");
  $("message").placeholder = list ? "Chat about it" : "Message";
  if (old && old.previousElementSibling === list) return;
  if (old) {
    old.previousElementSibling.hidden = false;
    old.remove();
  }
  if (!list) return;
  list.hidden = true;
  list.after(el("div", { className: "answers", role: "group", ariaLabel: "Answers" }, ...[...list.children].slice(0, -1).map((item, i) => {
    const text = `${list.start + i}. ${item.textContent.trim().replace(/\s+/g, " ")}`;
    return el("button", { type: "button", onclick: () => send("message", false, text) },
      el("span", {}, `${list.start + i}.`), el("span", {}, ...item.cloneNode(true).childNodes));
  })));
}

function ended(s) {
  if (s.status !== "ended") return "";
  const text = s.note || (s.needs ? "This agent stopped without a normal end. Replace it to continue its work, or end it."
    : "This session does not run in Herdr now, so you can only read it.");
  return el("p", { className: s.needs ? "note waiting" : "note" }, text);
}

function drawChat(s) {
  const box = $("chat");
  if (!chat) {
    box.replaceChildren(ended(s));
    return;
  }
  const first = !box.childElementCount;
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const old = drawnChat;
  drawnChat = new Map();
  for (const m of chat.messages) {
    const key = `${m.role} ${m.ts} ${m.text.length}`;
    drawnChat.set(key, old.get(key) || (m.role !== "user" ? response(m) : m.by === "COS" || m.by === "SCRIPT" ? fromOther(m) : bubble(m.text, m.waiting ? "Sent" : "")));
  }
  const last = chat.messages.at(-1);
  const parts = [chat.left_out ? el("p", { className: "note" }, `${chat.left_out} older messages are not shown.`) : "", ...drawnChat.values(),
    ended(s),
    s.status === "working" ? el("p", { className: "note" }, "The agent is working") : "",
    s.status === "blocked" ? el("p", { className: "note waiting" }, "The agent waits for you. Open the terminal view to answer.") : ""];
  const changed = [...drawnChat.keys()].at(-1) !== [...old.keys()].at(-1);
  const yourTurn = s.pane && last?.role === "agent" && !["working", "blocked", "ended"].includes(s.status);
  drawAnswers(yourTurn ? answersOf([...drawnChat.values()].at(-1)) : null);
  update(box, parts.filter(Boolean));
  if (first || (changed && atEnd)) { // show a new response from its start
    const newest = [...drawnChat.values()].at(-1);
    if (last?.role === "agent") box.scrollTop = newest.offsetTop - box.offsetTop - 8;
    else box.scrollTop = box.scrollHeight;
  } else if (atEnd) box.scrollTop = box.scrollHeight;
}

/** Ends the open session at once. Asks once before it replaces a session, and before it removes or starts work that no agent got. */
function askManage(what) {
  const s = open();
  if (what === "end" && !s.note) {
    manage(s, what);
    return;
  }
  const works = s.status === "working" ? "The agent works now, and this stops its work. " : s.status === "blocked" ? "The agent waits at a question, and this cancels the question. " : "";
  const text = s.note ? { end: "Remove this work? No agent gets it.", replace: "Start an agent with this work?" }[what]
    : `${works}Replace this session? Its state is saved in TASK.md first. A new session of the same agent then continues the task.`;
  $("notice").replaceChildren(text, el("br"),
    el("button", { type: "button", onclick: () => manage(s, what) }, what === "end" ? "End" : "Replace"),
    el("button", { type: "button", onclick: () => { $("notice").hidden = true; } }, "Cancel"));
  $("notice").hidden = false;
}

async function manage(s, what) {
  $("notice").hidden = true;
  replaced = what === "replace" ? s.id : "";
  $("end").disabled = $("replace").disabled = true; // a second tap does nothing
  try {
    const r = await api(`/api/sessions/${s.id}/${what}`, { method: "POST", body: "{}" });
    const answer = await r.json();
    if (!r.ok) throw new Error(answer.error);
    list = answer.list;
    drawList();
    drawSession();
  } catch (e) {
    say(e.message, 8000);
  } finally {
    $("end").disabled = $("replace").disabled = false;
  }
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
  closeChanges();
  $("message").value = drafts.get(id) || "";
  $("chat").replaceChildren();
  $("screen").textContent = "";
  $("notice").hidden = $("comment").hidden = true;
  drawImages();
  if (!keep) history.pushState(null, "", id ? `/?${id}` : "/");
  drawList();
  drawSession();
  request.abort();
}

function choose(name) {
  view = name;
  $("screen").textContent = "";
  screen = null;
  $("notice").hidden = $("comment").hidden = true; // "Send anyway" would send the comments of the other view
  drawSession();
  request.abort();
}

// ---------------------------------------------------------------- comments on parts of a response

const commentsKey = (s, where) => (where === "changes" ? `changes:${s.project}/${s.task}` : `comments:${s.session}`);
/** The comments of a view that are not sent: [{quote, text}], or those of changes.js. The browser keeps them when the page is closed. */
const commentsOf = (s, where = shownView(s)) => (s?.pane && (where === "changes" || (where === "chat" && s.session))
  ? JSON.parse(localStorage.getItem(commentsKey(s, where)) || "[]") : []);

function saveComments(s, comments, where = "chat") {
  if (comments.length) localStorage.setItem(commentsKey(s, where), JSON.stringify(comments));
  else localStorage.removeItem(commentsKey(s, where));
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
  const all = shownView(s) === "chat" ? commentsOf(s) : [];
  $("comments").dataset.session = shownView(s) === "chat" ? s.session : ""; // the other views do not show them here, so draw them again later
  $("comments").replaceChildren(...all.map((c, i) => el("div", { className: "comment" },
    el("blockquote", {}, c.quote),
    el("button", { type: "button", ariaLabel: `Remove comment ${i + 1}`, onclick: () => { change(i, (a) => a.splice(i, 1)); drawComments(s); drawSession(); } }, "Remove"),
    el("textarea", { rows: 1, value: c.text, placeholder: "Your comment", ariaLabel: `Comment ${i + 1}`, onkeydown: sendKey,
      oninput: (e) => change(i, (a) => { a[i].text = e.target.value; }) }))));
}

/** The selected text, if it starts in a response or in changed code. */
function selectedText() {
  const selection = getSelection();
  const start = selection.rangeCount && !selection.isCollapsed ? selection.getRangeAt(0).startContainer : null;
  const s = open();
  return start && s?.pane && (start.closest ? start : start.parentElement).closest("#chat .card .body, #diff-files .c") ? selection.toString().trim() : "";
}

let quote = "";
let quoted = null; // where the selected text is
let hideTimer = 0;
document.addEventListener("selectionchange", () => {
  clearTimeout(hideTimer);
  const text = selectedText();
  if (!text) { // a phone removes the selection before the button gets the tap
    hideTimer = setTimeout(() => { $("comment").hidden = true; }, 300);
    return;
  }
  quote = text;
  quoted = getSelection().getRangeAt(0).cloneRange();
  const button = $("comment");
  button.hidden = false;
  const box = getSelection().getRangeAt(0).getBoundingClientRect();
  const area = $(shownView(open()) === "changes" ? "diff-files" : "chat").getBoundingClientRect(); // a phone shows the button in a fixed place, so these values are not used there
  button.style.left = `${Math.max(area.left, Math.min(box.left, area.right - button.offsetWidth - 16))}px`;
  button.style.top = `${Math.max(area.top, Math.min(box.bottom + 6, area.bottom - button.offsetHeight - 6))}px`;
});

function addComment() {
  const s = open();
  $("comment").hidden = true;
  if (!s || !quote) return;
  if (shownView(s) === "changes") {
    const lines = selectedLines(quoted);
    getSelection().removeAllRanges();
    if (lines) startComment(lines.f, lines.items, lines.side);
    return;
  }
  saveComments(s, [...commentsOf(s), { quote, text: "" }]);
  quote = "";
  getSelection().removeAllRanges();
  drawComments(s);
  drawSession();
  const fields = $("comments").querySelectorAll("textarea");
  fields[fields.length - 1].focus();
}

/** One message with every comment under its text, and then the words of the message field. */
function withComments(comments, text, s, where) {
  if (!comments.length) return text;
  const short = (q) => (q.length > 700 ? `${q.slice(0, 400)} […] ${q.slice(-250)}` : q).replace(/\n{2,}/g, "\n").replace(/^/gm, "> ");
  if (where === "changes") return [...changesMessage(comments, s, short), text.trim()].filter(Boolean).join("\n\n");
  const parts = comments.map((c, i) => `${i + 1}. About this text:\n${short(c.quote)}\n${c.text.trim()}`);
  return ["My comments on your response:", ...parts, text.trim()].filter(Boolean).join("\n\n");
}

// ---------------------------------------------------------------- images for a message

function drawImages() {
  const all = images.get(openId) || [];
  $("images").hidden = !all.length;
  $("images").replaceChildren(...all.map((image, i) => el("div", {}, el("img", { src: image.address, alt: `Image ${i + 1}` }),
    el("button", { type: "button", ariaLabel: `Remove image ${i + 1}`, onclick: () => { all.splice(i, 1); drawImages(); } }, "Remove"))));
}

/** Draws the image again, at most 2000 pixels wide and high. This also removes the place where a photo was taken. */
async function smaller(file) {
  const image = await createImageBitmap(file);
  const scale = Math.min(1, 2000 / Math.max(image.width, image.height));
  const canvas = el("canvas", { width: Math.round(image.width * scale), height: Math.round(image.height * scale) });
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((r) => { canvas.toBlob(r, file.type === "image/jpeg" ? "image/jpeg" : "image/png", 0.9); });
}

async function addImages(files) {
  const id = openId;
  for (const file of files) {
    uploads += 1;
    say("Adding the image…");
    try {
      const blob = await smaller(file).catch(() => { throw new Error("The browser cannot read this image."); });
      const r = await api("/api/images", { method: "POST", body: blob });
      const answer = await r.json();
      if (!r.ok) throw new Error(answer.error);
      images.set(id, [...(images.get(id) || []), { path: answer.path, address: URL.createObjectURL(blob) }]);
      say("");
    } catch (e) {
      say(e.message, 8000);
    }
    uploads -= 1;
  }
  drawImages();
}

// ---------------------------------------------------------------- input

async function act(what, body) {
  const s = open();
  const buttons = [...$("session").querySelectorAll("#keys button, #write button, #notice button, .answers button")];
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

/** Sends the message field with the comments and images. An answer that the user chose comes first. */
async function send(what, force = false, answered = "") {
  const s = open();
  const where = shownView(s);
  const comments = commentsOf(s);
  const added = images.get(openId) || [];
  const text = [answered, withComments(comments, $("message").value, s, where), added.map((i) => `Image: ${i.path}`).join("\n")].filter((x) => x.trim()).join("\n\n");
  $("notice").hidden = true;
  if (uploads) {
    say("Wait until the image is added.", 5000);
    return;
  }
  if (!s || !text.trim()) return;
  const empty = comments.findIndex((c) => !c.text.trim());
  if (empty >= 0) {
    say("Write something in every comment, or remove the comment.", 5000);
    if (where === "changes") goToComment(comments[empty].id);
    else $("comments").querySelectorAll("textarea")[empty].focus();
    return;
  }
  const id = openId;
  const answer = await act(what, { text, force, session: s.session });
  if (!answer) return;
  if (answer.unfinished) {
    if (open() !== s && open()?.pane !== s.pane) return;
    $("notice").replaceChildren(`Not sent yet. The terminal's input field, or an open menu, already shows: “${answer.unfinished.slice(0, 200)}”`, el("br"),
      el("button", { type: "button", onclick: () => send(what, true, answered) }, "Send anyway, after that text"),
      el("button", { type: "button", onclick: () => { $("notice").hidden = true; choose("terminal"); } }, "Look at the terminal"));
    $("notice").hidden = false;
    return;
  }
  images.delete(id);
  drawImages();
  if (where === "changes") {
    const ids = comments.map((c) => c.id);
    saveComments(s, commentsOf(s, where).filter((c) => !ids.includes(c.id)), where);
    if (shownView(open()) === where) keep(drawAllFiles);
    say("Sent. The answer comes in \"Chat\".", 5000);
  } else if (comments.length) saveComments(s, commentsOf(s, where).slice(comments.length));
  // The server sends it to every device in a moment. Show it here at once, so that nobody presses an answer twice.
  if (what === "message" && open()?.session === s.session) chat?.messages.push({ role: "user", text, ts: answer.at, by: "USER", waiting: true });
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
    if (now === "changes") for (const [k, v] of Object.entries(changesQuery(s))) q.set(k, v);
    if (s?.pane && now === "terminal") q.set("pane", s.pane), q.set("screen_v", screen?.version || "");
    try {
      const r = await api(`/api/watch?${q}`, { signal });
      if (r.status === 403) {
        document.body.classList.add("open");
        refused((await r.json()).error);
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
        const next = list.next[replaced];
        if (next) {
          const here = openId === replaced;
          replaced = "";
          if (here) go(next);
        }
      }
      if (news.list || news.chat) drawSession();
      if (news.screen) drawScreen();
      if (news.diff && shownView(open()) === "changes") {
        takeChanges(news.diff);
        drawSession();
      }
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
$("end").onclick = () => askManage("end");
$("replace").onclick = () => askManage("replace");
$("type").onclick = () => send("type");
$("message").onkeydown = sendKey;
$("message").onpaste = (e) => {
  const files = [...e.clipboardData.files].filter((f) => f.type.startsWith("image/"));
  if (files.length) e.preventDefault(), addImages(files);
};
$("image").onclick = () => $("file").click();
$("file").onchange = () => {
  const files = [...$("file").files];
  $("file").value = ""; // so that the same image can be chosen again
  addImages(files);
};
$("comment").onpointerdown = (e) => e.preventDefault(); // keep the selection
$("comment").onclick = addComment;
$("wrap").checked = matchMedia("(max-width: 860px)").matches;
$("wrap").onchange = () => { drawScreen(); $("screen").scrollTop = $("screen").scrollHeight; };
$("to-chat").onclick = () => choose("chat");
$("to-terminal").onclick = () => choose("terminal");
$("to-changes").onclick = () => choose("changes");
$("back").onclick = () => go("");
addEventListener("popstate", () => go(idInAddress(), true));
document.addEventListener("visibilitychange", () => { if (!document.hidden) request.abort(); }); // a phone stops the page in the background, so ask again

stayAtEnd($("chat"), $("message"));
stayAtEnd($("screen"), $("message"));
drawSession();
listen();
