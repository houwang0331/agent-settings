"use strict";
// The view "Changes" of a session: what the agent changed in a worktree of the task, and comments on the changed lines.
// app.js calls drawChanges(), takeChanges() and changesQuery(), and sends the comments.

const SPLIT_WIDTH = 900; // the space for the code, in pixels, that split view needs
const MANY_LINES = 1000; // a file with more changed lines starts closed
const LARGE = 2_000_000; // above this size of all changes, every file starts closed
const MORE = 20; // unchanged lines that one click shows
const COLOR_LIMIT = 200_000; // a longer part of a file has no syntax colors, because they would take long
const COMMENT_LINES = 200; // the most lines that one comment quotes

const narrow = matchMedia("(max-width: 860px)"); // the page has its narrow layout, for example on a phone
const hasChanges = (s) => Boolean(s?.trees?.length && !narrow.matches);

let chosen = { tree: -1, what: "all" }; // what the user chose in the open session
let shown = nothing(""); // what the view shows now
let boxes = new Map(); // ID of a comment -> its element, so that the field stays while the user writes and the code around it changes
let typing = false; // the user composes a character, for example a Chinese one, and moving the field would break it
let late = false; // changes that wait for the end of `typing`
let focusOn = ""; // ID of the comment that gets the focus when its file is there
const folded = new Set(); // folders that the user closed in the file tree

function nothing(key) {
  return { key, version: "", info: null, files: new Map(), split: false, canWrite: false };
}

/** The address of the changes for the server: project, task, number of the worktree, and what to show */
function changesKey(s) {
  const numbers = s.trees.map(([n]) => n);
  return [s.project, s.task, numbers.includes(chosen.tree) ? chosen.tree : numbers.at(-1), chosen.what].join("/");
}
const treeOf = (key) => Number(key.split("/")[2]);

function changesQuery(s) {
  return { diff: changesKey(s), diff_v: shown.key === changesKey(s) ? shown.version : "" };
}

function closeChanges() {
  chosen = { tree: -1, what: "all" };
  clearChanges("");
}

function clearChanges(key) {
  shown = { ...nothing(key), split: shown.split, canWrite: shown.canWrite };
  boxes = new Map();
  focusOn = "";
  typing = late = false;
  $("diff-files").replaceChildren();
  $("diff-tree").replaceChildren();
  $("diff-files").scrollTop = 0;
}

// ---------------------------------------------------------------- the position of the text

/** The file at the top of the list: the one that the user reads. */
function reading() {
  const top = $("diff-files").getBoundingClientRect().top + 1;
  for (const f of shown.files.values()) if (f.el.getBoundingClientRect().bottom > top) return f;
  return null;
}

/** Makes a change above, below or in the text, and then scrolls so that the file that the user reads is in the same place.
 *  If the user writes a comment that is in view, the comment stays in the same place. */
function keep(action) {
  const box = $("diff-files");
  const focus = document.activeElement;
  const field = focus?.closest("#diff-files .comment") ? focus : null;
  const caret = field?.matches("textarea") ? [field.selectionStart, field.selectionEnd] : null;
  const area = box.getBoundingClientRect();
  const files = [...shown.files.values()];
  const first = files.indexOf(reading());
  const places = first < 0 ? [] : files.slice(first).map((f) => f.el); // if the file goes away, the next one takes its place
  if (field) {
    const r = field.getBoundingClientRect();
    if (r.bottom > area.top && r.top < area.bottom) places.unshift(field.closest(".comment"));
  }
  const tops = places.map((e) => e.getBoundingClientRect().top);
  action();
  if (caret && field.isConnected && document.activeElement !== field) { // the comment moved to another part of the page
    field.focus({ preventScroll: true });
    field.setSelectionRange(...caret);
  }
  const i = places.findIndex((e) => e.isConnected && e.getClientRects().length);
  if (i >= 0) box.scrollTop += places[i].getBoundingClientRect().top - tops[i];
}

/** Gives the box these children. A child that stays is not moved, because moving a field ends its focus. */
function place(box, parts) {
  const wanted = new Set(parts);
  for (const old of [...box.childNodes]) if (!wanted.has(old)) old.remove();
  let at = box.firstChild;
  for (const p of parts) {
    if (p === at) at = at.nextSibling;
    else box.insertBefore(p, at);
  }
}

// ---------------------------------------------------------------- the view

/** Shows the buttons and texts of the view, and all files again if the form changed or comments became possible. */
function drawChanges(s) {
  const key = changesKey(s);
  if (shown.key !== key) clearChanges(key);
  chosen.tree = treeOf(key); // so that the view stays here when the task gets another worktree
  const [, , tree, what] = key.split("/");
  $("diff-place").hidden = s.trees.length < 2;
  const options = s.trees.map(([n, name]) => el("option", { value: String(n) }, name));
  if ($("diff-place").textContent !== options.map((o) => o.textContent).join("")) $("diff-place").replaceChildren(...options);
  $("diff-place").value = tree;
  const info = shown.info;
  $("diff-all").hidden = Boolean(info && !info.problem && !info.has_all);
  $("diff-all").setAttribute("aria-pressed", (info?.what || what) === "all");
  $("diff-uncommitted").setAttribute("aria-pressed", (info?.what || what) === "uncommitted");
  $("diff-tree").hidden = localStorage.getItem("diff:tree") === "0";
  $("diff-tree-button").setAttribute("aria-pressed", !$("diff-tree").hidden);
  $("diff-about").replaceChildren(...about(info));
  const canWrite = Boolean(s.pane);
  const wantsSplit = localStorage.getItem("diff:form") !== "one";
  const width = $("diff-files").clientWidth;
  const split = width ? wantsSplit && width >= SPLIT_WIDTH : shown.split;
  $("diff-split").setAttribute("aria-pressed", split);
  $("diff-one").setAttribute("aria-pressed", !split);
  $("diff-split").title = wantsSplit && !split ? "The window is too narrow for two columns. Hide the list of files, or make the window wider." : "";
  $("diff-split").classList.toggle("waits", wantsSplit && !split);
  if (split !== shown.split) {
    const f = reading();
    shown.split = split;
    shown.canWrite = canWrite;
    keep(drawAllFiles);
    f?.el.scrollIntoView({ block: "start" });
  } else if (canWrite !== shown.canWrite) {
    shown.canWrite = canWrite;
    keep(drawAllFiles);
  }
}

function about(info) {
  if (!info || info.problem) return [];
  const sum = (name) => info.files.reduce((n, f) => n + f[name], 0);
  const base = info.base && `${info.base.name ? `since ${info.base.name}, commit ` : "since the last commit "}${info.base.commit} of ${time(info.base.date)}`;
  return [`${info.files.length} file${info.files.length === 1 ? "" : "s"} `, counts({ add: sum("add"), del: sum("del") }),
    ` · ${info.branch ? `branch ${info.branch}` : "no branch"}`, base ? ` · ${base}` : ""];
}

const counts = (f) => el("span", { className: "counts" }, f.add ? el("span", { className: "plus" }, `+${f.add}`) : "", f.add && f.del ? " " : "",
  f.del ? el("span", { className: "minus" }, `−${f.del}`) : "");

/** Takes the new list of changed files from the server. */
function takeChanges(news) {
  shown.version = news.version;
  shown.info = news;
  if (typing) late = true;
  else drawFiles();
}

/** Puts the files of the newest list on the page, and asks for the lines of those that changed. */
function drawFiles() {
  late = false;
  const { info } = shown;
  keep(() => {
    const old = shown.files;
    shown.files = new Map(info.files.map((meta) => [meta.file, old.get(meta.file) || newFile(meta)]));
    for (const meta of info.files) {
      const f = shown.files.get(meta.file);
      const changed = JSON.stringify(f.meta) !== JSON.stringify(meta);
      f.meta = meta;
      if (changed || !f.head.childNodes.length) drawHead(f);
    }
    const none = info.problem || (info.files.length ? "" : info.what === "all"
      ? `There are no changes since ${info.base.name}. After a merge, this is normal.` : "There are no uncommitted changes.");
    place($("diff-files"), [lostComments(), none ? el("p", { className: "empty" }, none) : null, ...[...shown.files.values()].map((f) => f.el)].filter(Boolean));
  });
  drawFileTree();
  for (const f of shown.files.values()) load(f);
}

function drawAllFiles() {
  for (const f of shown.files.values()) if (f.loaded) drawFile(f);
  if (shown.info) drawLost();
}

// ---------------------------------------------------------------- one file

function newFile(meta) {
  const f = { meta, closed: shown.info.size > LARGE || meta.add + meta.del > MANY_LINES, loaded: "", loading: false, failed: false, hunks: [], total: 0,
    opened: new Map(), texts: new Map() }; // opened: first line of a hidden part -> how many lines are shown; texts: line number -> unchanged line
  f.head = el("button", { type: "button", className: "file-head", onclick: () => foldFile(f, !f.closed) });
  f.rows = el("div", { className: "rows" });
  f.el = el("section", { className: "file" }, f.head, f.rows);
  f.el.file = f;
  return f;
}

function drawHead(f) {
  const { meta } = f;
  const n = f.closed ? commentsOf(open(), "changes").filter((c) => isIn(c, f)).length : 0;
  f.head.setAttribute("aria-expanded", !f.closed);
  f.head.replaceChildren(el("span", { className: "arrow" }, f.closed ? "▸" : "▾"), el("b", {}, meta.file),
    meta.old ? el("small", {}, `was ${meta.old}`) : "", counts(meta),
    ...[{ new: "New", deleted: "Deleted", renamed: "Renamed" }[meta.kind], meta.note, meta.binary && "Binary, or larger than 5 MB",
      n && `${n} comment${n === 1 ? "" : "s"}`].filter(Boolean).map((t) => el("small", {}, t)));
}

function foldFile(f, closed) {
  f.closed = closed;
  const above = f.el.getBoundingClientRect().top < $("diff-files").getBoundingClientRect().top;
  drawFile(f);
  if (closed && above) f.el.scrollIntoView({ block: "start" }); // the user closed it from the middle of its lines
  load(f);
}

let arrived = []; // files whose lines are there, but not on the page yet
let drawTimer = 0;

/** Asks for the lines of an open file, if the page does not have the newest ones. */
async function load(f) {
  const { hash, file, binary } = f.meta;
  if (f.closed || f.loading || f.loaded === hash) return;
  if (binary) {
    Object.assign(f, { loaded: hash, hunks: [], total: 0 });
    drawFile(f);
    return;
  }
  f.loading = true;
  const { key } = shown;
  let answer = null;
  try {
    const r = await api(`/api/diff/file?${new URLSearchParams({ diff: key, file })}`);
    if (r.ok) answer = await r.json();
    f.failed = !r.ok && r.status !== 404; // 404: the file has no changes any more, and the next list says so
  } catch {
    f.failed = true;
  }
  f.loading = false;
  if (key !== shown.key || shown.files.get(file) !== f) return;
  if (answer) {
    f.next = answer;
    arrived.push(f);
    clearTimeout(drawTimer);
    drawTimer = setTimeout(drawArrived, arrived.length < 40 ? 15 : 0); // many files in one step, because each step measures the page
  } else if (f.failed) drawFile(f);
  if (f.meta.hash !== hash) load(f); // it changed again
}

function drawArrived() {
  if (typing) {
    late = true;
    return;
  }
  const files = arrived.filter((f) => shown.files.get(f.meta.file) === f && f.next);
  arrived = [];
  if (!files.length) return;
  keep(() => {
    for (const f of files) {
      Object.assign(f, { loaded: f.next.hash, hunks: f.next.hunks, total: f.next.total, next: null, opened: new Map(), texts: new Map() });
      drawFile(f);
    }
  });
  goToComment();
}

const withoutReturn = (line) => line.replace(/\r$/, ""); // the end of a line in a file from Windows

/** The lines of a file with syntax colors, as HTML for each line, or null. highlight.js writes HTML in the code as text. */
function colors(lines, file) {
  const name = file.split("/").at(-1).toLowerCase();
  const language = name.includes(".") ? name.split(".").at(-1) : name;
  const text = lines.map(withoutReturn).join("\n");
  if (!hljs.getLanguage(language) || text.length > COLOR_LIMIT) return null;
  const open = []; // a comment or a text can go over several lines, so its color starts again on each line
  const out = [""];
  for (const part of hljs.highlight(text, { language, ignoreIllegals: true }).value.split(/(<span[^>]*>|<\/span>|\n)/)) {
    if (part === "\n") {
      out[out.length - 1] += "</span>".repeat(open.length);
      out.push(open.join(""));
      continue;
    }
    if (part === "</span>") open.pop();
    else if (part.startsWith("<span")) open.push(part);
    out[out.length - 1] += part;
  }
  return out.length === lines.length ? out : null;
}

/** The HTML for each line of a changed part. The old and the new code get their colors separately. */
function hunkColors(h, file) {
  const side = (sign) => {
    const places = h.lines.flatMap((line, i) => (line[0] === " " || line[0] === sign ? [i] : []));
    const html = colors(places.map((i) => h.lines[i].slice(1)), file);
    return new Map(places.map((i, n) => [i, html && html[n]]));
  };
  const [old, now] = [side("-"), side("+")];
  return h.lines.map((line, i) => (line[0] === "-" ? old : now).get(i) || null);
}

/** What a file shows from top to bottom: lines {sign, old, new, text, html, noEnd} and hidden parts {from, count, hidden, where}. */
function itemsOf(f) {
  const out = [];
  let old = 1, now = 1;
  const unchanged = (from, count) => {
    const numbers = Array.from({ length: count }, (_, i) => from + i);
    const html = colors(numbers.map((n) => f.texts.get(n)), f.meta.file);
    numbers.forEach((n, i) => out.push({ sign: " ", old: n, new: n + now - old, text: f.texts.get(n), html: html && html[i] }));
  };
  const hidden = (count, where) => {
    if (count <= 0) return;
    const o = f.opened.get(old) || { top: 0, bottom: 0 };
    const top = Math.min(o.top, count), bottom = Math.min(o.bottom, count - top);
    if (top) unchanged(old, top);
    if (top + bottom < count) out.push({ from: old, count, hidden: count - top - bottom, where });
    if (bottom) unchanged(old + count - bottom, bottom);
  };
  f.hunks.forEach((h, i) => {
    hidden(h.old - old, i ? "middle" : "first");
    [old, now] = [h.old, h.new];
    h.html ||= hunkColors(h, f.meta.file);
    h.lines.forEach((line, n) => {
      const sign = line[0];
      if (sign === "\\") {
        if (out.length) out.at(-1).noEnd = true;
        return;
      }
      out.push({ sign, old: sign === "+" ? null : old, new: sign === "-" ? null : now, text: line.slice(1), html: h.html[n] });
      if (sign !== "+") old += 1;
      if (sign !== "-") now += 1;
    });
  });
  hidden(f.total - old + 1, "last");
  return out;
}

/** The rows of split view: [left, right] for lines, or one hidden part. The first removed line is next to the first added line. */
function pairs(items) {
  const out = [];
  let left = [], right = [];
  const flush = () => {
    for (let i = 0; i < Math.max(left.length, right.length); i++) out.push([left[i], right[i]]);
    left = [];
    right = [];
  };
  for (const item of items) {
    if (item.sign === "-") {
      if (right.length) flush();
      left.push(item);
    } else if (item.sign === "+") right.push(item);
    else {
      flush();
      out.push(item.sign ? [item, item] : item);
    }
  }
  flush();
  return out;
}

const SIGNS = { "+": "add", "-": "del", " ": "same" };

function numberCell(item, side) {
  const cell = el("span", { className: `n ${side} ${item ? SIGNS[item.sign] : "none"}` }, item?.[side] ? String(item[side]) : "");
  if (item?.[side]) Object.assign(cell, { line: item, side });
  return cell;
}

function codeCell(item, side) {
  const cell = el("span", { className: `c ${side} ${item ? SIGNS[item.sign] : "none"}` });
  if (!item) return cell;
  if (item.html) cell.innerHTML = item.html;
  else cell.textContent = withoutReturn(item.text);
  if (item.noEnd) cell.classList.add("no-end");
  cell.line = item;
  return cell;
}

function hiddenRow(f, item) {
  const more = (all) => el("button", { type: "button", onclick: () => openLines(f, item, all) }, all ? "Show all" : `Show ${MORE}`);
  return el("div", { className: "hidden-lines" }, `${item.hidden} unchanged line${item.hidden === 1 ? "" : "s"}`, item.hidden > MORE ? more(false) : "", more(true));
}

function drawFile(f) {
  drawHead(f);
  f.rows.hidden = f.closed || f.meta.binary;
  f.el.classList.toggle("split", shown.split);
  if (f.closed) {
    f.rows.replaceChildren();
    return;
  }
  if (!f.loaded) {
    f.rows.replaceChildren(f.failed ? el("p", { className: "file-note" }, "The page could not get the lines of this file. ",
      el("button", { type: "button", onclick: () => load(f) }, "Try again")) : "");
    return;
  }
  const items = itemsOf(f);
  const rows = [];
  const rowOf = new Map(); // line -> its row
  for (const r of shown.split ? pairs(items) : items) {
    if (r.count) {
      rows.push(hiddenRow(f, r));
      continue;
    }
    const cells = shown.split ? [numberCell(r[0], "old"), codeCell(r[0], "old"), numberCell(r[1], "new"), codeCell(r[1], "new")]
      : [numberCell(r, "old"), numberCell(r, "new"), codeCell(r, "")];
    rows.push(el("div", { className: "row" }, ...cells));
    for (const item of shown.split ? r : [r]) rowOf.set(item, rows.at(-1));
  }
  const last = items.findLast((i) => i.sign);
  f.rows.style.setProperty("--digits", String(Math.max(last?.old || 0, last?.new || 0, 100)).length);
  const top = [], below = new Map(); // row -> the comments under it
  for (const c of commentsOf(open(), "changes").filter((x) => isIn(x, f))) {
    const row = rowOf.get(findLine(c, items));
    if (row) below.set(row, [...(below.get(row) || []), commentBox(c, true)]);
    else top.push(commentBox(c, false));
  }
  const text = !rows.length && !f.meta.binary && !f.meta.note ? { renamed: "Only the name changed.", new: "This file is empty." }[f.meta.kind] : "";
  place(f.rows, [...top, ...(text ? [el("p", { className: "file-note" }, text)] : []), ...rows.flatMap((r) => [r, ...(below.get(r) || [])])]);
}

/** Shows more unchanged lines: before the first change those next to it, between two changes some at both ends. */
async function openLines(f, item, all) {
  const { key } = shown;
  const o = f.opened.get(item.from) || { top: 0, bottom: 0 };
  const more = all ? item.hidden : Math.min(MORE, item.hidden);
  const top = item.where === "first" ? 0 : item.where === "last" ? more : Math.ceil(more / 2);
  const start = item.from + o.top, end = item.from + item.count - o.bottom; // the hidden lines, without `end`
  const wanted = [[start, start + top], [end - (more - top), end]].filter(([a, b]) => b > a);
  try {
    for (const [a, b] of wanted) {
      const r = await api(`/api/diff/lines?${new URLSearchParams({ diff: key, file: f.meta.file, first: a, last: b - 1 })}`);
      const answer = await r.json();
      if (!r.ok) throw new Error(answer.error);
      if (key !== shown.key || answer.hash !== f.loaded) return; // the file changed, and its new lines come soon
      answer.lines.forEach((text, i) => f.texts.set(a + i, text));
      if (answer.lines.length !== b - a) throw new Error("The page could not get these lines.");
    }
  } catch (e) {
    say(e.message, 5000);
    return;
  }
  f.opened.set(item.from, { top: o.top + top, bottom: o.bottom + more - top });
  if (!typing) keep(() => drawFile(f));
}

// ---------------------------------------------------------------- the file tree

function drawFileTree() {
  const root = { path: "", folders: new Map(), items: [] };
  for (const f of shown.files.values()) {
    let at = root;
    for (const name of f.meta.file.split("/").slice(0, -1)) {
      if (!at.folders.has(name)) {
        const folder = { name, path: `${at.path}${name}/`, folders: new Map(), items: [] };
        at.folders.set(name, folder);
        at.items.push(folder);
      }
      at = at.folders.get(name);
    }
    at.items.push(f);
  }
  const draw = (item) => {
    if (item.meta) {
      item.link = el("button", { type: "button", className: `${item.meta.kind}`, title: item.meta.file, onclick: () => item.el.scrollIntoView({ block: "start" }) },
        el("span", {}, item.meta.file.split("/").at(-1)), counts(item.meta));
      return item.link;
    }
    let { name } = item;
    while (item.items.length === 1 && !item.items[0].meta) { // a folder that has only a folder
      [item] = item.items;
      name += `/${item.name}`;
    }
    const { path } = item;
    return el("details", { open: !folded.has(path), ontoggle: (e) => folded[e.target.open ? "delete" : "add"](path) },
      el("summary", {}, name), ...item.items.map(draw));
  };
  const top = $("diff-tree").scrollTop;
  $("diff-tree").replaceChildren(...root.items.map(draw));
  $("diff-tree").scrollTop = top;
  markReading();
}

function markReading() {
  const now = reading();
  for (const f of shown.files.values()) {
    if (f === now) f.link?.setAttribute("aria-current", "true");
    else f.link?.removeAttribute("aria-current");
  }
  const r = now?.link?.getBoundingClientRect(), area = $("diff-tree").getBoundingClientRect();
  if (r?.height && (r.top < area.top || r.bottom > area.bottom)) $("diff-tree").scrollTop += r.top - area.top - area.height / 3;
}

// ---------------------------------------------------------------- comments
// A comment: {id, tree, place, file, side, old, new, lines, text}. side: "old", "new" or "both". old and new: [first, last] line number, or null.
// lines: the lines of the code, each with its first character. A comment belongs to the task, so it stays when the session is replaced.

const isIn = (c, f) => c.file === f.meta.file && c.tree === treeOf(shown.key);

function changeComments(action) {
  const s = open();
  if (!s?.pane) return; // the comments of an ended session stay as they are
  const all = commentsOf(s, "changes");
  saveComments(s, action(all) || all, "changes");
  labelSend(s);
}

const onSide = (items, side) => items.filter((i) => i.sign && (side === "both" || i[side]));

/** The last line of this comment in the file, or null if its text is not there. The nearest place wins, and gives the comment its new number. */
function findLine(c, items) {
  const lines = onSide(items, c.side);
  const side = c.side === "both" ? (c.new ? "new" : "old") : c.side;
  let best = null, distance = Infinity;
  for (let i = 0; i + c.lines.length <= lines.length; i++) {
    if (!c.lines.every((line, n) => lines[i + n].text === line.slice(1))) continue;
    const found = lines.slice(i, i + c.lines.length);
    const d = Math.abs((found.find((x) => x[side])?.[side] ?? Infinity) - c[side][0]);
    if (d < distance || !best) [best, distance] = [found, d];
  }
  if (!best) return null;
  const now = numbersOf(best, c.side);
  if (JSON.stringify([now.old, now.new]) !== JSON.stringify([c.old, c.new])) {
    Object.assign(c, now);
    changeComments((all) => all.map((x) => (x.id === c.id ? { ...x, ...now } : x)));
  }
  return best.at(-1);
}

function numbersOf(lines, side) {
  const range = (name) => {
    const all = lines.map((x) => x[name]).filter(Boolean);
    return all.length && (side === name || side === "both") ? [all[0], all.at(-1)] : null;
  };
  return { old: range("old"), new: range("new") };
}

/** For example "new lines 12 to 15" */
function linesText(c) {
  return ["old", "new"].filter((side) => c[side]).map((side) => {
    const [a, b] = c[side];
    return `${side} line${a === b ? ` ${a}` : `s ${a} to ${b}`}`;
  }).join(", ");
}

function commentBox(c, hasLine) {
  let box = boxes.get(c.id);
  if (!box) {
    box = el("div", { className: "comment" }, el("span", {}), el("button", { type: "button", onclick: () => removeComment(c) }, "Remove"),
      el("blockquote", {}, c.lines.join("\n")),
      el("textarea", { rows: 1, value: c.text, placeholder: "Your comment", ariaLabel: "Comment", onkeydown: sendKey, oninput: (e) => {
        const text = e.target.value;
        changeComments((all) => (all.some((x) => x.id === c.id) ? all.map((x) => (x.id === c.id ? { ...x, text } : x)) : [...all, { ...c, text }]));
      } }));
    boxes.set(c.id, box);
  }
  box.querySelector("span").textContent = hasLine ? `Comment on ${linesText(c)}`
    : `Comment on ${c.file}, ${linesText(c)}. ${c.tree === treeOf(shown.key) ? "The line changed, or it is hidden now." : `It is in ${c.place}.`}`;
  box.querySelector("blockquote").hidden = hasLine;
  return box;
}

/** The comments whose file is not in the list now, for example because it has no changes any more. */
function lostComments() {
  const all = commentsOf(open(), "changes").filter((c) => c.tree !== treeOf(shown.key) || !shown.files.has(c.file));
  const box = $("diff-lost") || el("div", { id: "diff-lost" });
  place(box, all.map((c) => commentBox(c, false)));
  return all.length ? box : null;
}

function drawLost() {
  const old = $("diff-lost");
  const box = lostComments();
  if (!box) old?.remove();
  else if (!old) $("diff-files").prepend(box);
}

function redraw(c) {
  const f = shown.files.get(c.file);
  if (f && isIn(c, f)) drawFile(f);
  else drawLost();
}

function removeComment(c) {
  changeComments((all) => all.filter((x) => x.id !== c.id));
  boxes.delete(c.id);
  keep(() => redraw(c));
}

/** Starts a comment on these lines, or goes to the empty one that is already there. */
function startComment(f, items, side) {
  const s = open();
  const lines = items.slice(0, COMMENT_LINES);
  const c = { id: crypto.getRandomValues(new Uint32Array(2)).join("-"), tree: treeOf(shown.key), place: s.trees.find(([n]) => n === treeOf(shown.key))?.[1] || "",
    file: f.meta.file, side, ...numbersOf(lines, side), lines: lines.map((x) => x.sign + x.text), text: "" };
  const old = commentsOf(s, "changes").find((x) => !x.text.trim() && isIn(x, f) && linesText(x) === linesText(c));
  if (!old) changeComments((all) => [...all, c]);
  keep(() => drawFile(f));
  goToComment((old || c).id);
}

/** Puts the cursor in a comment. If its file is closed, the file opens first. */
function goToComment(id = focusOn) {
  focusOn = "";
  const c = id && commentsOf(open(), "changes").find((x) => x.id === id);
  if (!c) return;
  const box = boxes.get(id);
  if (box?.isConnected) {
    box.scrollIntoView({ block: "nearest" });
    box.querySelector("textarea").focus({ preventScroll: true });
    return;
  }
  const f = shown.files.get(c.file);
  if (!f) return;
  focusOn = id;
  if (f.closed) foldFile(f, false);
  if (boxes.get(id)?.isConnected) goToComment(id);
}

/** The lines of the selected text, on one side in split view: {f, items, side}, or null */
function selectedLines(range) {
  const start = range.startContainer.nodeType === Node.TEXT_NODE ? range.startContainer.parentElement : range.startContainer;
  const f = start.closest(".file")?.file;
  if (!f) return null;
  const side = shown.split ? $("diff-files").dataset.side || (start.closest(".c.old") ? "old" : "new") : "";
  const items = [];
  for (const cell of f.rows.querySelectorAll(side ? `.c.${side}` : ".c")) {
    if (!cell.line || !range.intersectsNode(cell)) continue;
    const part = document.createRange();
    part.selectNodeContents(cell);
    const whole = range.comparePoint(cell, 0) === 0;
    if (cell.contains(range.startContainer)) part.setStart(range.startContainer, range.startOffset);
    if (cell.contains(range.endContainer)) part.setEnd(range.endContainer, range.endOffset);
    if (part.toString() || (whole && !cell.line.text)) items.push(cell.line);
  }
  if (!items.length) return null;
  const removed = items.filter((i) => i.sign === "-").length;
  return { f, items, side: side || (!removed ? "new" : removed === items.length ? "old" : "both") };
}

/** One message with the place and the lines of each comment. The lines are there because line numbers change while the agent works. */
function changesMessage(comments, s, short) {
  return ["My comments on your changes (\"+\" is a new line, \"-\" a removed line):", ...comments.map((c, i) =>
    `${i + 1}. ${s.trees.length > 1 ? `${c.place}: ` : ""}${c.file}, ${linesText(c)}:\n${short(c.lines.join("\n"))}\n${c.text.trim()}`)];
}

// ---------------------------------------------------------------- input

function chooseForm(form) {
  localStorage.setItem("diff:form", form);
  drawSession();
}

function chooseChanges(change) {
  chosen = { ...chosen, tree: treeOf(shown.key), ...change };
  drawSession();
  request.abort();
}

$("diff-one").onclick = () => chooseForm("one");
$("diff-split").onclick = () => chooseForm("split");
$("diff-all").onclick = () => chooseChanges({ what: "all" });
$("diff-uncommitted").onclick = () => chooseChanges({ what: "uncommitted" });
$("diff-place").onchange = (e) => chooseChanges({ tree: Number(e.target.value) });
$("diff-tree-button").onclick = () => {
  localStorage.setItem("diff:tree", $("diff-tree").hidden ? "1" : "0");
  drawSession();
};
$("diff-files").addEventListener("scroll", () => requestAnimationFrame(markReading), { passive: true });
$("diff-files").addEventListener("pointerdown", (e) => { // only the side where the selection starts can be selected
  const side = shown.split && e.target.closest(".c")?.classList;
  if (side) $("diff-files").dataset.side = side.contains("old") ? "old" : "new";
  else if (!e.target.closest(".comment")) delete $("diff-files").dataset.side;
});
$("diff-files").addEventListener("click", (e) => {
  const cell = e.target.closest(".n");
  if (!cell?.line || !shown.canWrite) return;
  const side = !shown.split && cell.line.new ? "new" : cell.side;
  startComment(cell.closest(".file").file, [cell.line], side);
});
$("diff-files").addEventListener("compositionstart", () => { typing = true; });
$("diff-files").addEventListener("compositionend", () => {
  typing = false;
  if (!late) return;
  setTimeout(() => { // after the browser put the character into the field
    if (shown.info) drawFiles();
    drawArrived();
  });
});
narrow.addEventListener("change", () => {
  drawSession();
  request.abort();
});
new ResizeObserver(() => requestAnimationFrame(() => { if (!$("changes").hidden) drawSession(); })).observe($("diff-files"));
