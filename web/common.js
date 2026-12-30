"use strict";
// Shared by the tabs: the key, requests, the list of projects and tasks, and Markdown.

const $ = (id) => document.getElementById(id);
const KEY = "card-token";

// Takes the key from the address or from pasted text. A chat app can add characters such as ** after a link.
function saveKey(text) {
  const key = text.trim().replace(/^.*#/, "").match(/^[\w-]+/);
  if (key) localStorage.setItem(KEY, key[0]);
  return Boolean(key);
}
if (location.hash.length > 1) {
  saveKey(location.hash);
  history.replaceState(null, "", location.pathname + location.search);
}
// A link to a page that is already open changes only the part after #, and the browser does not load the page again.
addEventListener("hashchange", () => { if (saveKey(location.hash)) location.replace(location.pathname + location.search); });

// The server refuses a request from another device without X-Page, because only this page can send it, and no other website.
const api = (path, options = {}) =>
  fetch(path, { ...options, headers: { "X-Page": "1", "X-Card-Token": localStorage.getItem(KEY) || "" } });

let sayTimer = 0;
function say(text, ms = 0) {
  clearTimeout(sayTimer);
  $("status").textContent = text;
  if (ms) sayTimer = setTimeout(() => say(""), ms);
}

/** Keeps a box at the end of its text when it becomes smaller, for example because the message field becomes larger. */
function stayAtEnd(box, field) {
  const atEnd = (height) => box.scrollHeight - box.scrollTop - height < 40;
  const goToEnd = () => { box.scrollTop = box.scrollHeight; };
  let height = 0;
  new ResizeObserver(() => {
    if (box.clientHeight < height && atEnd(height)) goToEnd();
    height = box.clientHeight;
  }).observe(box);
  // Safari moves the box when a long text replaces selected text, before the observer runs.
  let wasAtEnd = false;
  field.addEventListener("beforeinput", () => { wasAtEnd = atEnd(box.clientHeight); });
  field.addEventListener("input", () => { if (wasAtEnd) goToEnd(); wasAtEnd = false; });
}

function el(tag, attributes = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attributes)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k in e) e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...children.filter((c) => c !== null && c !== ""));
  return e;
}

function refused(error) {
  if (!["127.0.0.1", "localhost"].includes(location.hostname)) { // another device never uses the key
    $("stage").replaceChildren(el("div", { className: "card" }, el("h1", {}, "The page refused this device"), el("p", {}, error)));
    return;
  }
  const input = el("input", { id: "key", type: "text", autocomplete: "off", autocapitalize: "off", spellcheck: false });
  const use = () => { if (saveKey(input.value)) location.reload(); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") use(); });
  $("stage").replaceChildren(el("div", { className: "card" },
    el("h1", {}, "This page has no valid key"),
    el("p", {}, "Run: page.py open. Or paste the full link or the key here."),
    el("label", { htmlFor: "key" }, "Link or key"), input,
    el("div", { className: "foot" }, el("button", { type: "button", onclick: use }, "Open the page"))));
}

async function copy(text, button) {
  const label = button.textContent;
  let ok = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch { // the browser allows the clipboard only on https and on 127.0.0.1
    const area = el("textarea", { value: text, readOnly: true, className: "offscreen" });
    document.body.append(area);
    area.select();
    ok = document.execCommand("copy");
    area.remove();
  }
  button.textContent = ok ? "Copied" : "Not copied";
  setTimeout(() => { button.textContent = label; }, 1500);
}

// ---------------------------------------------------------------- the list of projects and tasks

function time(iso) {
  const d = new Date(iso);
  const t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${t}`;
}

const dot = (label) => el("span", { className: "dot", role: "img", ariaLabel: label, title: label });

/** A link in the list. A normal click stays on this page. */
const row = (href, isOpen, action, ...children) => el("a", { href, ...(isOpen ? { "aria-current": "page" } : {}),
  onclick: (e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); action(); } } }, ...children);

/** A part that the user can open and close. The page remembers the choice. */
function fold(name, title, isOpen, ...children) {
  const key = `fold:${name}`;
  const saved = localStorage.getItem(key);
  const box = el("details", { open: saved === null ? isOpen : saved === "1" }, el("summary", {}, title), ...children);
  box.addEventListener("toggle", () => localStorage.setItem(key, box.open ? "1" : "0"));
  return box;
}

/** Draws items under their project and task. The items are sorted, and a project or task has the place of its first item.
 *  `button` makes the buttons for a task. A closed project shows a dot if one of its links has a dot. */
function drawTree(items, tasks, link, button = () => "") {
  const unique = (list) => [...new Set(list)].filter(Boolean);
  const part = (title, ...children) => fold(title, el("span", {}, title), true, ...children);
  const fresh = el("div", {});
  for (const p of unique([...items.map((x) => x.project), ...tasks.map(([project]) => project)])) {
    const mine = items.filter((x) => x.project === p);
    const names = unique([...mine.map((x) => x.task), ...tasks.filter(([project]) => project === p).map(([, task]) => task)]);
    fresh.append(part(p, ...mine.filter((x) => !x.task).map(link),
      ...names.flatMap((t) => [el("h3", {}, el("span", {}, t), button(p, t)), ...mine.filter((x) => x.task === t).map(link)])));
  }
  const other = items.filter((x) => !x.project);
  if (other.length) fresh.append(part("Other", ...other.map(link)));
  for (const box of fresh.children) {
    const first = box.querySelector("a .dot");
    if (first) box.querySelector("summary span").prepend(dot(first.title));
  }
  if (fresh.innerHTML === $("list").innerHTML) return; // change the page only if something looks different
  const top = $("side").scrollTop;
  $("list").replaceChildren(...fresh.childNodes);
  $("side").scrollTop = top;
}

// ---------------------------------------------------------------- Markdown

// html: false writes HTML in the text as text, and markdown-it refuses addresses such as javascript:.
const md = window.markdownit({ html: false, linkify: true });
md.linkify.set({ fuzzyLink: false, fuzzyEmail: false }); // "server.py" and "install.sh" are not web addresses
const web = (address) => /^https?:\/\//i.test(address || "");
md.renderer.rules.image = (tokens, i) => `<span class="picture" title="${md.utils.escapeHtml(tokens[i].attrGet("src"))}">[Picture: ${md.utils.escapeHtml(tokens[i].content || tokens[i].attrGet("src"))}]</span>`;
md.renderer.rules.th_open = md.renderer.rules.td_open = (tokens, i, options, env, self) => {
  const side = (tokens[i].attrGet("style") || "").match(/right|center/); // the page refuses style attributes
  tokens[i].attrs = side ? [["class", side[0]]] : null;
  return self.renderToken(tokens, i, options);
};
md.renderer.rules.link_open = (tokens, i, options, env, self) => {
  const t = tokens[i];
  if (web(t.attrGet("href"))) {
    t.attrSet("target", "_blank");
    t.attrSet("rel", "noopener noreferrer");
  } else { // the page cannot open a local path, so the address is shown when the pointer is on the text
    t.attrSet("title", t.attrGet("href"));
    t.attrs = t.attrs.filter(([name]) => name !== "href");
  }
  return self.renderToken(tokens, i, options);
};

/** {body: the element, headings: its headings} */
function markdown(text) {
  const front = text.match(/^---\n([\s\S]*?)\n---(?:\n|$)/);
  const body = el("div", { className: "body" });
  body.innerHTML = md.render(front ? "```yaml\n" + front[1] + "\n```\n" + text.slice(front[0].length) : text);
  for (const code of body.querySelectorAll("pre > code")) {
    const language = (code.className.match(/language-(\S+)/) || [])[1];
    const source = code.textContent;
    if (language && hljs.getLanguage(language)) code.innerHTML = hljs.highlight(source, { language, ignoreIllegals: true }).value;
    const button = el("button", { type: "button", className: "copy", onclick: () => copy(source, button) }, "Copy");
    const box = el("div", { className: "code" });
    code.parentElement.replaceWith(box);
    box.append(el("div", { className: "bar" }, el("span", {}, language || "text"), button), el("pre", { tabIndex: 0 }, code));
  }
  for (const table of body.querySelectorAll("table")) {
    const box = el("div", { className: "table", tabIndex: 0 });
    table.replaceWith(box);
    box.append(table);
  }
  for (const item of body.querySelectorAll("li")) {
    const first = item.firstChild?.nodeName === "P" ? item.firstChild.firstChild : item.firstChild;
    const box = first?.nodeType === Node.TEXT_NODE && first.data.match(/^\s*\[([ xX])\]\s/);
    if (box) {
      first.data = (box[1] === " " ? "☐ " : "☑ ") + first.data.slice(box[0].length);
      item.classList.add("todo");
    }
  }
  const headings = [...body.querySelectorAll("h1, h2, h3")];
  headings.forEach((h, i) => { h.id = `h-${i}`; });
  return { body, headings };
}
