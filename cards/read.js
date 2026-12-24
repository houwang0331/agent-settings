"use strict";
// The reading page: a list of long replies and Markdown files, and the text of one of them.

let pages = [];
let version = "";
let openId = location.pathname.slice(1);
let drawn = ""; // id and stamp of the text on the screen
let last = 0; // the newest request for a text; an older answer is ignored

function when(iso) {
  const d = new Date(iso);
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${time}`;
}

function drawList() {
  $("list").replaceChildren(...pages.map((p) =>
    el("li", {}, el("a", {
      href: `/${p.id}`, className: `${p.unread ? "unread" : ""} ${p.stamp ? "" : "gone"}`,
      ...(p.id === openId ? { "aria-current": "page" } : {}),
      onclick: (e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); go(p.id); } },
    }, el("b", {}, p.title), el("small", {}, `${p.source === "file" ? "File" : "Reply"} · ${p.place} · ${when(p.at)}`)))));
  const unread = pages.filter((p) => p.unread).length;
  document.title = `${unread ? `(${unread}) ` : ""}${pages.find((p) => p.id === openId)?.title || "Reading"}`;
}

function go(id, keep = false) {
  openId = id;
  if (!keep) history.pushState(null, "", `/${id}`);
  drawn = "";
  show();
}

async function show() {
  document.body.classList.toggle("open", Boolean(openId));
  drawList();
  const p = pages.find((x) => x.id === openId);
  if (!openId) {
    drawn = "";
    $("toc").hidden = true;
    $("stage").replaceChildren(el("p", { className: "empty" }, pages.length
      ? "Choose a page from the list." : "No pages yet. Long replies and new Markdown files appear here."));
    return;
  }
  const key = `${openId} ${p?.stamp}`;
  if (key === drawn) return;
  const same = drawn.startsWith(`${openId} `);
  const mine = ++last;
  const r = await api(`/api/pages/${openId}`);
  const page = await r.json();
  if (mine !== last) return;
  drawn = key;
  if (!r.ok) {
    $("toc").hidden = true;
    $("stage").replaceChildren(el("p", { className: "empty" }, page.error));
    return;
  }
  const y = scrollY;
  const { body, headings } = markdown(page.text);
  const all = el("button", { type: "button", onclick: () => copy(page.text, all) }, "Copy Markdown");
  $("stage").replaceChildren(el("article", { className: "card" },
    el("p", { className: "meta" }, el("span", { className: "kind" }, page.source === "file" ? "File" : "Reply"),
      el("span", {}, page.place), el("span", {}, page.agent), el("span", {}, when(page.at)), all),
    page.path ? el("p", { className: "from" }, page.path) : "",
    page.prompt ? el("p", { className: "from" }, `You asked: ${page.prompt}`) : "",
    body));
  $("toc").hidden = headings.length < 3;
  $("toc").replaceChildren(...headings.map((h) =>
    el("button", { type: "button", className: h.tagName.toLowerCase(), onclick: () => h.scrollIntoView() }, h.textContent)));
  scrollTo(0, same ? y : 0); // a changed file stays at the place where the user reads
  if (same) say("The file changed. This is the new text.", 4000);
  if (page.unread) api(`/api/pages/${page.id}/seen/${page.stamp}`, { method: "POST" });
}

async function listen() {
  let lost = false;
  for (;;) {
    try {
      const r = await api(`/api/pages?v=${version}`);
      if (r.status === 403) {
        document.body.classList.add("open");
        askForKey();
        return;
      }
      if (!r.ok) throw new Error("server error");
      const news = await r.json();
      if (lost) say("");
      lost = false;
      if (news.version !== version) {
        pages = news.pages;
        $("questions").hidden = !news.questions;
        $("questions").textContent = `${news.questions} question${news.questions === 1 ? "" : "s"}`;
        await show();
        version = news.version;
      }
    } catch {
      if (!lost) say("The page server is not running. It starts again with the next page.");
      lost = true;
      await new Promise((r) => setTimeout(r, 1500));
    }
  }
}

$("back").onclick = () => { openId = ""; history.pushState(null, "", "/"); show(); };
addEventListener("popstate", () => { if (location.hash.length < 2) go(location.pathname.slice(1), true); });

listen();
