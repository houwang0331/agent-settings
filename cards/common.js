"use strict";
// Shared by the reading page and the card page: the key, requests, and Markdown.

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

const api = (path, options = {}) =>
  fetch(path, { ...options, headers: { "X-Card-Token": localStorage.getItem(KEY) || "" } });

let sayTimer = 0;
function say(text, ms = 0) {
  clearTimeout(sayTimer);
  $("status").textContent = text;
  if (ms) sayTimer = setTimeout(() => say(""), ms);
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

function askForKey() {
  const input = el("input", { id: "key", type: "text", autocomplete: "off", autocapitalize: "off", spellcheck: false });
  const use = () => { if (saveKey(input.value)) location.reload(); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") use(); });
  $("stage").replaceChildren(el("div", { className: "card" },
    el("h1", {}, "This page has no valid key"),
    el("p", {}, "On the computer, run: card.py open. On a phone, paste the full link or the key here."),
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

// ---------------------------------------------------------------- Markdown

// html: false writes HTML in the text as text, and markdown-it refuses addresses such as javascript:.
const md = window.markdownit({ html: false, linkify: true });
md.linkify.set({ fuzzyLink: false, fuzzyEmail: false }); // "server.py" and "install.sh" are not web addresses
const web = (address) => /^https?:\/\//i.test(address || "");
md.renderer.rules.image = (tokens, i) => `<span class="picture">[Picture: ${md.utils.escapeHtml(tokens[i].content || tokens[i].attrGet("src"))}]</span>`;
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
