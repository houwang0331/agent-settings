"""Questions of the user about one page. A short agent answers, and it can change this page. Standard library only.

The agent can only read files. For a change, it returns the old and the new text, and `apply` puts them into the page.
Nothing of the conversation is saved: the browser sends the earlier questions and answers again.
"""
from __future__ import annotations

import re
from pathlib import Path

import background as B
import pagelib as P
import tasklib as T

PROMPT = Path(__file__).with_name("page-ask.md")
EDIT = re.compile(r"^<{7} OLD[ \t]*\n(.*?)\n={7}[ \t]*\n(.*?)\n?>{7} NEW[ \t]*$", re.S | re.M)
MARK = re.compile(r"^(?:<{7} OLD|>{7} NEW)", re.M)
PICTURE = re.compile(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]{200,}")
PAGE_LETTERS = 400_000  # a longer page does not fit in the context of the agent


def shorten(html: str) -> tuple[str, list[str]]:
    """The page with a short name for each picture, and the pictures. An agent cannot read their content here."""
    pictures = list(dict.fromkeys(PICTURE.findall(html)))
    for i, p in enumerate(pictures):
        html = html.replace(p, f"data:picture-{i + 1};")
    return html, pictures


def apply(html: str, edits: list[tuple[str, str]]) -> str:
    """The page with these changes. Every old text must occur exactly once."""
    text, pictures = shorten(html)
    for old, new in edits:
        n = text.count(old) if old else 0
        if n != 1:
            where = "does not occur in the page" if not n else f"occurs {n} times in the page"
            raise P.Refused(f"The agent wanted to change a text that {where}: “{T.one_line(old)[:120]}”.")
        text = text.replace(old, new)
    for i, p in enumerate(pictures):
        text = text.replace(f"data:picture-{i + 1};", p)
    if re.search(r"data:picture-\d+;", text):
        raise P.Refused("The agent used a picture that does not exist.")
    return text


def prompt(path: Path, html: str, question: str, quote: str, history: list[dict]) -> str:
    page = shorten(html)[0]
    if len(page) > PAGE_LETTERS:
        raise P.Refused("This page is too long for a question.")

    def about(quote):
        return f"The user selected this text on the page:\n<selected>\n{quote}\n</selected>\n" if quote else ""
    earlier = "".join(f"<earlier>\n{about(h['quote'])}Question: {h['question']}\nYour answer: {h['answer']}\n</earlier>\n\n" for h in history)
    rules = T.read(PROMPT).format(path=path, projects=T.PROJECTS, data=T.DATA)
    return f"{rules}\n<page>\n{page}\n</page>\n\n{earlier}{about(quote)}Question: {question}\n"


def ask(path: Path, question: str, quote: str, history: list[dict], gone=lambda: False) -> dict:
    """{answer, changed, problem}. If the user left the page before the answer came, the page is not changed."""
    html = P.read(path)

    def parts(text):
        edits = EDIT.findall(text)
        rest = EDIT.sub("", text).strip()
        if MARK.search(rest):
            raise ValueError("a change in the answer has the wrong form")
        return re.sub(r"\n{3,}", "\n\n", rest), edits
    answer, edits = B.run(prompt(path, html, question, quote, history), read=True, check=parts)
    changed, problem = False, ""
    if edits and not gone():
        try:
            P.change(path, html, apply(html, edits))
            changed = True
        except (P.Refused, OSError) as e:
            problem = f"The page is not changed. {e}"
    return {"answer": answer, "changed": changed, "problem": problem}
