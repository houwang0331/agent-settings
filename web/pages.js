"use strict";
// The tab with pages: a list with a search, one page in a frame, and questions about this page.

let pages = []; // the newest first
let version = "";
const nameOf = () => decodeURIComponent((location.pathname.match(/^\/pages\/([^/]+)$/) || [])[1] || (location.pathname.startsWith("/p-") ? location.pathname.slice(1) : ""));
let openName = nameOf();
let drawn = ""; // name and stamp of the page in the frame
let last = 0; // the newest request for a page; an older answer is ignored
let polling = new AbortController();

const address = (name) => `/api/pages/${encodeURIComponent(name)}`;

let deleting = ""; // the page whose line asks if it should be deleted

function line(p) {
  const page = row(`/pages/${encodeURIComponent(p.name)}`, p.name === openName, () => go(p.name),
    el("b", {}, p.title), el("small", {}, [time(p.at), p.place].filter(Boolean).join(" · ")));
  const button = (text, label, action) => el("button", { type: "button", ariaLabel: label, onclick: action }, text);
  const ask = (name) => { deleting = name; drawList(); $("list").querySelector(".sure button:last-child")?.focus(); };
  if (p.name !== deleting) return el("div", { className: "line" }, page, button("Delete", `Delete ${p.title}`, () => ask(p.name)));
  return el("div", { className: "line sure" }, page, el("p", { role: "alert" }, "Delete permanently?"),
    button("Delete", `Delete ${p.title} permanently`, () => remove(p.name)), button("Cancel", "Cancel", () => ask("")));
}

async function remove(name) {
  deleting = "";
  const r = await api(`${address(name)}/delete`, { method: "POST", body: "{}" });
  if (!r.ok) say((await r.json()).error, 5000);
  pages = pages.filter((p) => p.name !== name);
  if (openName === name) go("");
  else drawList();
  refresh();
}

function drawList() {
  const fresh = pages.map(line);
  $("list").replaceChildren(...(fresh.length ? fresh : [el("p", { className: "none" }, $("search").value.trim() ? "No page contains these words." : "No pages yet.")]));
}

function go(name, keep = false) {
  if (name !== openName) {
    newConversation();
    openChat(false);
  }
  openName = name;
  if (!keep) history.pushState(null, "", name ? `/pages/${encodeURIComponent(name)}` : "/pages");
  drawn = "";
  show();
}

// ---------------------------------------------------------------- the page in its frame

// The key of this website is in the browser, so nothing of a page may run or load. `sandbox` without allow-scripts blocks
// every script, and these rules block everything that is not in the file. allow-same-origin lets this tab read the selected text.
const RULES = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'">`;

function frame(html, title, y) {
  const f = el("iframe", { title });
  f.setAttribute("sandbox", "allow-same-origin allow-popups allow-popups-to-escape-sandbox");
  f.addEventListener("load", () => {
    const d = f.contentDocument;
    if (!d) return;
    for (const a of d.querySelectorAll("a")) {
      const href = a.getAttribute("href") || "";
      if (web(href)) {
        a.setAttribute("target", "_blank");
        a.setAttribute("rel", "noopener noreferrer");
      } else if (href.startsWith("#")) a.setAttribute("href", `about:srcdoc${href}`); // Safari takes "#x" for an address of this tab
      else a.removeAttribute("href");
    }
    f.contentWindow.scrollTo(0, y); // a changed page stays at the place where the user reads
  });
  f.srcdoc = RULES + html;
  $("frame").replaceChildren(f);
}

function empty(text) {
  $("page").hidden = true;
  openChat(false);
  $("frame").replaceChildren();
  $("stage").replaceChildren(el("p", { className: "empty" }, text));
}

async function show() {
  document.body.classList.toggle("open", Boolean(openName));
  drawList();
  const p = pages.find((x) => x.name === openName);
  if (!openName) {
    document.title = "Pages";
    drawn = "";
    empty(pages.length ? "Choose a page from the list." : "No pages yet. Type /page in a session to make one.");
    return;
  }
  if (p && `${openName} ${p.stamp}` === drawn) return;
  const mine = ++last;
  const r = await api(address(openName));
  const page = await r.json();
  if (mine !== last) return;
  if (!r.ok) {
    drawn = "";
    empty(page.error);
    return;
  }
  const key = `${openName} ${page.stamp}`;
  if (key === drawn) return;
  const same = drawn.startsWith(`${openName} `);
  drawn = key;
  document.title = page.title;
  $("stage").replaceChildren();
  $("page").hidden = false;
  $("title").textContent = page.title;
  $("about").textContent = [time(page.at), page.place].filter(Boolean).join(" · ");
  $("undo").hidden = !page.undo;
  frame(page.html, page.title, same ? $("frame").firstChild?.contentWindow?.scrollY || 0 : 0);
}

async function post(what, body = {}, options = {}) {
  const r = await api(`${address(openName)}/${what}`, { ...options, method: "POST", body: JSON.stringify(body) });
  const answer = await r.json();
  if (!r.ok) throw new Error(answer.error);
  return answer;
}

$("undo").onclick = async () => {
  try {
    await post("undo");
    refresh();
  } catch (e) { say(e.message, 5000); }
};

// ---------------------------------------------------------------- the chat about the page

let talk = []; // {quote, question, answer} of this conversation; only here, and gone when the user leaves the page
let quote = "";
let selected = "";
let hidden = 0; // rounds without a selection
let asking = null;

/** The chat is below the page, and it is open only when the user wants it. */
function openChat(open) {
  $("chat").hidden = !open;
  $("open-chat").hidden = open;
}

function newConversation() {
  asking?.abort(); // the server then does not change the page
  asking = null;
  talk = [];
  $("answers").replaceChildren();
  $("question").value = "";
  $("send").disabled = false;
  setQuote("");
}

function setQuote(text) {
  quote = text;
  $("quote").firstChild.textContent = text;
  $("quote").hidden = !text;
}

const frameWindow = () => $("frame").firstChild?.contentWindow;

// Safari reports no events from a frame without scripts, so this looks at the selection again and again.
setInterval(() => {
  const w = frameWindow();
  const s = w?.document?.getSelection();
  const text = s && !s.isCollapsed ? s.toString().trim() : "";
  const button = $("about-text");
  if (!text) { // a phone removes the selection before the button gets the tap
    if (++hidden > 1) button.hidden = true;
    return;
  }
  hidden = 0;
  selected = text.slice(0, 8000);
  button.hidden = false;
  const box = s.getRangeAt(0).getBoundingClientRect();
  const area = $("frame").getBoundingClientRect(); // a phone shows the button in a fixed place, so these values are not used there
  button.style.left = `${Math.max(area.left + 8, Math.min(area.left + box.left, area.right - button.offsetWidth - 20))}px`;
  button.style.top = `${Math.max(area.top + 8, Math.min(area.top + box.bottom + 6, area.bottom - button.offsetHeight - 8))}px`;
}, 250);

$("about-text").onpointerdown = (e) => e.preventDefault(); // keep the selection
$("about-text").onclick = () => {
  const s = frameWindow().document.getSelection();
  const from = s.rangeCount ? s.getRangeAt(0).startContainer : null;
  openChat(true);
  setQuote(selected);
  (from?.closest ? from : from?.parentElement)?.scrollIntoView({ block: "nearest" }); // the chat can cover this text
  s.removeAllRanges();
  $("about-text").hidden = true;
  $("question").focus();
};
$("quote").lastChild.onclick = () => setQuote("");

async function ask() {
  const question = $("question").value.trim();
  if (!question || asking) return;
  const mine = asking = new AbortController();
  const about = quote;
  const wait = el("p", { className: "wait" }, "The agent reads the page …");
  const mineBox = el("div", { className: "mine" }, about ? el("blockquote", {}, about) : "", el("p", {}, question));
  $("answers").append(mineBox, wait);
  wait.scrollIntoView({ block: "nearest" });
  $("question").value = "";
  setQuote("");
  $("send").disabled = true;
  try {
    const a = await post("ask", { question, quote: about, history: talk }, { signal: mine.signal });
    if (asking !== mine) return;
    const answer = [a.answer, a.changed ? "*The page is changed.*" : "", a.problem].filter(Boolean).join("\n\n");
    talk.push({ question, quote: about, answer });
    wait.replaceWith(el("div", { className: "answer" }, markdown(answer).body));
    mineBox.scrollIntoView({ block: "start" });
    if (a.changed) refresh();
  } catch (e) {
    if (asking !== mine) return;
    mineBox.remove();
    wait.className = "wait problem";
    wait.textContent = e instanceof TypeError ? "The page server did not answer. Ask again." : e.message;
    $("question").value ||= question;
    if (!quote) setQuote(about);
  }
  asking = null;
  $("send").disabled = false;
}

$("open-chat").onclick = () => {
  openChat(true);
  $("question").focus();
};
$("close").onclick = () => {
  openChat(false); // the conversation stays until the user leaves the page
  $("open-chat").focus();
};
$("send").onclick = ask;
$("question").onkeydown = (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); ask(); } };

// ---------------------------------------------------------------- news from the server

/** Asks for the list now, for example after another search. */
function refresh() {
  version = "";
  polling.abort();
}

async function listen() {
  let lost = false;
  for (;;) {
    polling = new AbortController();
    const { signal } = polling;
    try {
      const r = await api(`/api/pages?v=${version}&q=${encodeURIComponent($("search").value.trim())}`, { signal });
      if (r.status === 403) {
        document.body.classList.add("open");
        empty("");
        refused((await r.json()).error);
        return;
      }
      if (!r.ok) throw new Error("server error");
      const news = await r.json();
      if (signal.aborted) continue;
      if (lost) say("");
      lost = false;
      if (news.version !== version) {
        pages = news.pages;
        version = news.version;
        await show();
      }
    } catch {
      if (signal.aborted) continue;
      if (!lost) say("The page server is not running. It starts again when an agent finishes a turn.");
      lost = true;
      await new Promise((r) => setTimeout(r, 1500));
    }
  }
}

let typing = 0;
$("search").oninput = () => { clearTimeout(typing); typing = setTimeout(refresh, 200); };
$("back").onclick = () => go("");
document.addEventListener("visibilitychange", () => { if (!document.hidden) polling.abort(); }); // as in app.js
addEventListener("popstate", () => { if (location.hash.length < 2) go(nameOf(), true); });

stayAtEnd($("answers"), $("question"));
listen();
