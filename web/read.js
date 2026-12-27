"use strict";
// The page with files: a list of Markdown files and pictures, and the content of one of them.

let pages = []; // the last changed first
let tasks = [];
let version = "";
const idOf = () => (location.pathname.startsWith("/p-") ? location.pathname.slice(1) : "");
let openId = idOf();
let drawn = ""; // id and stamp of the text on the screen
let last = 0; // the newest request for a text; an older answer is ignored

const link = (p) => row(`/${p.id}`, p.id === openId, () => go(p.id),
  el("b", {}, p.unread ? dot("New or changed") : "", p.title), el("small", {}, [time(p.at), p.folder].filter(Boolean).join(" · ")));

function drawList() {
  drawTree("files:", pages, tasks, link);
  const unread = pages.filter((p) => p.unread).length;
  document.title = `${unread ? `(${unread}) ` : ""}${pages.find((p) => p.id === openId)?.title || "Files"}`;
}

function go(id, keep = false) {
  openId = id;
  if (!keep) history.pushState(null, "", `/${id}`);
  drawn = "";
  show();
}

/** Puts the picture in the place of its description. It comes with the key, so its address alone opens nothing. */
async function loadPicture(id, place, src = "") {
  const r = await api(`/api/pages/${id}/picture?src=${encodeURIComponent(src)}`);
  if (!r.ok) {
    place.textContent = `[Picture not found: ${src || place.textContent}]`;
    return;
  }
  const address = URL.createObjectURL(await r.blob());
  const img = el("img", { alt: place.textContent, src: address, onload: () => URL.revokeObjectURL(address) });
  place.replaceWith(img);
}

async function show() {
  document.body.classList.toggle("open", Boolean(openId));
  drawList();
  const p = pages.find((x) => x.id === openId);
  if (!openId) {
    drawn = "";
    $("toc").hidden = true;
    $("stage").replaceChildren(el("p", { className: "empty" }, pages.length
      ? "Choose a file from the list." : "No files yet. New Markdown files and the files of your tasks appear here."));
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
  const { body, headings } = page.picture ? { body: el("div", { className: "body" }, el("span", { className: "picture" }, page.title)), headings: [] } : markdown(page.text);
  for (const p of body.querySelectorAll(".picture")) {
    if (!web(p.title)) loadPicture(page.id, p, p.title); // the page loads nothing from other websites
  }
  const all = el("button", { type: "button", onclick: () => copy(page.text, all) }, "Copy Markdown");
  $("stage").replaceChildren(el("article", { className: "card" },
    el("p", { className: "meta" }, el("span", { className: "kind" }, page.picture ? "Picture" : "File"),
      el("span", {}, [page.project, page.task].filter(Boolean).join(" / ") || "Other"), el("span", {}, time(page.at)), page.picture ? "" : all),
    el("p", { className: "from" }, page.path),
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
        refused((await r.json()).error);
        return;
      }
      if (!r.ok) throw new Error("server error");
      const news = await r.json();
      if (lost) say("");
      lost = false;
      if (news.version !== version) {
        pages = news.pages;
        tasks = news.tasks;
        await show();
        version = news.version;
      }
    } catch {
      if (!lost) say("The page server is not running. It starts again when an agent finishes a turn.");
      lost = true;
      await new Promise((r) => setTimeout(r, 1500));
    }
  }
}

$("back").onclick = () => { openId = ""; history.pushState(null, "", "/files"); show(); };
addEventListener("popstate", () => { if (location.hash.length < 2) go(idOf(), true); });

listen();
