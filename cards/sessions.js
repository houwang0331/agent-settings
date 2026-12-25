"use strict";
// Small test page: agent sessions in Herdr, the terminal screen of one of them, a message field and keys.

const STATES = { working: "Working", idle: "Idle", done: "Done", blocked: "Waiting for you", unknown: "Unknown state" };
const KEYS = [["1"], ["2"], ["3"], ["4"], ["↑", "up"], ["↓", "down"], ["←", "left"], ["→", "right"], ["Space", "space"], ["Tab", "tab"],
  ["Enter", "enter"], ["Esc", "esc"]];
let sessions = [];
let openId = decodeURIComponent(location.search.slice(1));
let watch = new AbortController();
let shownText = "";
const drafts = new Map(); // the words typed for each session

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const path = (what) => `/api/sessions/${openId}/${what}`;

function draw() {
  $("list").replaceChildren(...sessions.map((s) =>
    el("li", {}, el("a", { href: `?${s.id}`, ...(s.id === openId ? { "aria-current": "page" } : {}),
      onclick: (e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); go(s.id); } } },
    el("b", {}, s.title || s.id),
    el("small", {}, `${s.place} · ${s.agent} · `, el("span", { className: s.status === "blocked" ? "waiting" : "" }, STATES[s.status] || s.status))))));
  const s = sessions.find((x) => x.id === openId);
  document.body.classList.toggle("open", Boolean(openId));
  $("session").hidden = !openId;
  $("stage").hidden = Boolean(openId);
  $("state").textContent = s ? STATES[s.status] || s.status : "This session has ended";
  $("state").classList.toggle("waiting", s?.status === "blocked");
  $("where").textContent = s ? `${s.title} · ${s.place} · ${s.agent}` : "";
  document.title = s?.title || "Sessions";
}

/** Long lines wrap and stay under the start of their own text, and separator lines are cut. */
function drawScreen(text) {
  shownText = text;
  const wrap = $("wrap").checked;
  $("screen").classList.toggle("wrapped", wrap);
  if (!wrap) {
    $("screen").textContent = text;
    return;
  }
  $("screen").replaceChildren(...text.split("\n").map((line) => {
    if (/^\s{30,}/.test(line)) line = line.trimStart(); // text at the right side of a wide terminal
    const row = el("div", { className: /^\s*[─━═╌╍┄┅-]{20,}\s*$/.test(line) ? "rule" : "" }, line || " ");
    const indent = line.match(/^\s*(?:[❯›⏺●⎿✻•-]\s+)?(?:\d+\.\s+)?/)[0].length;
    row.style.paddingLeft = `${indent}ch`;
    row.style.textIndent = `-${indent}ch`;
    return row;
  }));
}

function go(id, keep = false) {
  drafts.set(openId, $("message").value);
  openId = id;
  $("message").value = drafts.get(id) || "";
  drawScreen("");
  if (!keep) history.pushState(null, "", id ? `?${id}` : location.pathname);
  draw();
  watch.abort();
  watch = new AbortController();
  if (id) showScreen(id, watch.signal);
}

async function showScreen(id, signal) {
  let version = "";
  while (!signal.aborted) {
    try {
      const r = await fetch(`/api/sessions/${id}/screen?v=${version}`, { signal, headers: { "X-Card-Token": localStorage.getItem(KEY) || "" } });
      const news = await r.json();
      if (signal.aborted) return;
      if (!r.ok) throw new Error(news.error);
      if (news.version === version) continue;
      const box = $("screen");
      const atEnd = !version || box.scrollHeight - box.scrollTop - box.clientHeight < 40; // do not move the text while the user reads
      version = news.version;
      drawScreen(news.screen);
      if (atEnd) box.scrollTop = box.scrollHeight;
    } catch (e) {
      if (signal.aborted) return;
      say(`No new screen: ${e.message}`, 3000);
      await wait(2000);
    }
  }
}

async function act(what, body) {
  const buttons = [...$("session").querySelectorAll("button")];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const r = await api(path(what), { method: "POST", body: JSON.stringify(body) });
    if (!r.ok) throw new Error((await r.json()).error);
    say("Sent", 1500);
    return true;
  } catch (e) {
    say(e.message);
    return false;
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

async function send(what) {
  const id = openId;
  const text = $("message").value;
  if (!text.trim() || !(await act(what, { text }))) return;
  if (openId === id) $("message").value = "";
  else drafts.delete(id);
}

async function listen() {
  let version = "";
  for (;;) {
    try {
      const r = await api(`/api/sessions?v=${version}`);
      if (r.status === 403) {
        $("stage").hidden = false;
        document.body.classList.add("open");
        askForKey();
        return;
      }
      const news = await r.json();
      if (!r.ok) throw new Error(news.error);
      if (news.version !== version) {
        ({ sessions, version } = news);
        draw();
      }
    } catch (e) {
      say(`No new list: ${e.message}`, 3000);
      await wait(2000);
    }
  }
}

$("keys").append(...KEYS.map(([label, key = label]) => el("button", { type: "button", onclick: () => act("keys", { keys: [key] }) }, label)));
$("send").onclick = () => send("message");
$("type").onclick = () => send("type");
$("message").onkeydown = (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); send("message"); } };
$("wrap").checked = matchMedia("(max-width: 860px)").matches;
$("wrap").onchange = () => {
  drawScreen(shownText);
  $("screen").scrollTop = $("screen").scrollHeight; // a question is at the end of the screen
};
$("back").onclick = () => go("");
addEventListener("popstate", () => go(decodeURIComponent(location.search.slice(1)), true));

if (openId) go(openId, true);
listen();
