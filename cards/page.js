"use strict";
// The card page. It asks the server for changes and holds each request open until something changes.
// A card's HTML runs in a separate frame.

const PAUSE = 600; // ms without input after the card changes, so that a second press does not answer the next card
let cards = [];
let version = "";
let shownId = "";
let position = 0;
let readyAt = 0;
let sending = false;
let first = true;
const seen = new Set();
const drafts = new Map(); // the words typed on each card, kept while the user looks at another card

const shown = () => cards.find((c) => c.id === shownId);

// ---------------------------------------------------------------- the shown card

function draw() {
  const c = shown();
  readyAt = Date.now() + PAUSE;
  if (!c) {
    $("stage").replaceChildren(el("p", { className: "empty" }, "No card needs you now. This page shows the next one when it arrives."));
    return;
  }
  seen.add(c.id);
  const words = el("textarea", { id: "words", value: drafts.get(c.id) || "", oninput: (e) => drafts.set(c.id, e.target.value) });
  const choices = c.actions.map((a, i) =>
    el("button", { type: "button", className: a.default ? "choice default" : "choice", onclick: () => answer(a.id, a.label) },
      el("kbd", {}, String(i + 1)), el("b", {}, a.label), a.default ? el("i", {}, "Recommended") : "", a.detail ? el("small", {}, a.detail) : ""));
  const time = new Date(c.created).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("stage").replaceChildren(
    el("article", { className: "card" },
      el("p", { className: "meta" }, el("span", { className: "kind" }, "Question"),
        el("span", {}, c.place), c.agent ? el("span", {}, c.agent) : "", el("span", {}, time)),
      el("h1", {}, c.title),
      markdown(c.body).body,
      c.images.length ? el("div", { className: "pictures" }, ...c.images.map((im) =>
        el("figure", {}, el("a", { href: im.src, target: "_blank", rel: "noopener" }, el("img", { src: im.src, alt: im.caption || "Picture" })),
          im.caption ? el("figcaption", {}, im.caption) : ""))) : "",
      c.frame ? el("iframe", { src: c.frame, sandbox: "allow-scripts", title: "Drawing of this card" }) : "",
      el("div", { className: "choices" }, ...choices),
      el("label", { htmlFor: "words" }, "Your words (optional). They are sent with the choice that you click."), words,
      el("div", { className: "foot" }, el("button", { type: "button", id: "chat", onclick: () => answer("chat", "Chat about it") }, "Chat about it"),
        el("span", {}, `Keys: 1 to ${c.actions.length} choose. ⌘Enter in the text field sends your words without a choice.`)),
      el("p", { className: "alone", id: "alone", hidden: true }, `No agent is waiting now. Your answer is saved. Then tell the agent: read card ${c.id}`)));
  drawWaiting();
}

function drawWaiting() {
  const c = shown();
  // A new card gets a few seconds, because its command starts to wait after the card is saved.
  if ($("alone")) $("alone").hidden = c.waiting || Date.now() - Date.parse(c.created) < 5000;
}

function drawPager() {
  const fresh = cards.filter((c) => !seen.has(c.id));
  $("pager").hidden = cards.length < 2;
  $("place").textContent = `${position + 1} / ${cards.length}`;
  $("new").hidden = !fresh.length;
  $("new").textContent = `${fresh.length} new`;
  document.title = cards.length ? `(${cards.length}) Cards` : "Cards";
}

function show(id) {
  shownId = id;
  position = Math.max(0, cards.findIndex((c) => c.id === id));
  draw();
  drawPager();
}

const step = (by) => { if (cards.length > 1) show(cards[(position + by + cards.length) % cards.length].id); };

async function answer(choice, label) {
  const c = shown();
  if (!c || sending || Date.now() < readyAt) return;
  sending = true;
  for (const b of $("stage").querySelectorAll("button")) b.disabled = true;
  try {
    const r = await api(`/api/cards/${c.id}/answer`, { method: "POST", body: JSON.stringify({ choice, words: drafts.get(c.id) || "" }) });
    if (!r.ok) throw new Error((await r.json()).error);
    drafts.delete(c.id);
    update(cards.filter((x) => x.id !== c.id));
    say(`Sent for "${c.title}": ${label}`, 4000);
  } catch (e) {
    for (const b of $("stage").querySelectorAll("button")) b.disabled = false;
    say(`Not sent. ${e.message}`);
  } finally {
    sending = false;
  }
}

// ---------------------------------------------------------------- changes from the server

function update(list) {
  const old = new Set(cards.map((c) => c.id));
  const arrived = list.filter((c) => !old.has(c.id));
  const had = shown();
  cards = list;
  if (shown()) {
    position = cards.findIndex((c) => c.id === shownId); // a new card never replaces the one that the user reads
    drawWaiting();
    drawPager();
  } else {
    if (had && !sending) say("The agent closed a card.", 4000);
    show(cards.length ? cards[Math.min(position, cards.length - 1)].id : "");
  }
  if (!first) arrived.forEach(notify);
  first = false;
}

function notify(c) {
  if (!("Notification" in window) || Notification.permission !== "granted" || document.hasFocus()) return;
  const n = new Notification(c.title, { body: c.place, tag: c.id });
  n.onclick = () => { window.focus(); if (cards.some((x) => x.id === c.id)) show(c.id); n.close(); };
}

async function listen() {
  let lost = false;
  for (;;) {
    try {
      const r = await api(`/api/cards?v=${version}`);
      if (r.status === 403) {
        askForKey();
        return;
      }
      if (!r.ok) throw new Error("server error");
      const news = await r.json();
      if (lost) say("");
      lost = false;
      if (news.version !== version) {
        version = news.version;
        if (!sending) update(news.cards);
        else version = ""; // ask again after the answer is saved
      }
    } catch {
      if (!lost) say("The card server is not running. It starts again with the next card.");
      lost = true;
      await new Promise((r) => setTimeout(r, 1500));
    }
  }
}

$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("new").onclick = () => { const c = cards.find((x) => !seen.has(x.id)); if (c) show(c.id); };

if ("Notification" in window && Notification.permission === "default") {
  $("notify").hidden = false;
  $("notify").onclick = async () => { await Notification.requestPermission(); $("notify").hidden = true; };
}

document.addEventListener("keydown", (e) => {
  if (e.isComposing || e.repeat) return; // Enter and digits also choose words in a Chinese input method
  const typing = e.target instanceof HTMLTextAreaElement;
  if (typing) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && e.target.value.trim()) { e.preventDefault(); answer("chat", "Chat about it"); }
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const action = /^[1-9]$/.test(e.key) && shown()?.actions[Number(e.key) - 1];
  if (action) answer(action.id, action.label);
  else if (e.key === "ArrowLeft") step(-1);
  else if (e.key === "ArrowRight") step(1);
});

addEventListener("message", (e) => {
  const frame = document.querySelector("iframe");
  const height = Number(e.data?.cardHeight);
  if (frame && e.source === frame.contentWindow && height > 0) frame.style.height = `${Math.min(height, 5000)}px`;
});

listen();
