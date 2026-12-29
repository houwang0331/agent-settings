---
name: page
description: Write an HTML page that the user reads carefully on the local web page, from a Markdown file or from a request. Use only when the user asks for a page.
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/page.py:*)
---

# Write a page for the user

1. Find out what the page is about. The user names a Markdown file, or asks for a new text, for example an explanation or a comparison. If neither is clear, ask.
2. Copy `template.html`, next to this file, to a temporary folder outside the project, and write the page in it. Set the `<title>`: the list and the search use it.
3. Run `python3 ~/repos/agent-settings/bin/page.py add <file.html>`. It saves the page and opens the browser. If it refuses the file, correct what it names and run it again.
4. Give the user the address in one sentence. Do not repeat the content in the chat.

If the sandbox blocks the command, ask for permission to run it outside the sandbox: it writes to `~/data/agentic-code/web` and uses a local port.

## Content

1. From a Markdown file, keep the full content: every section, table, number, code block and link. Correct nothing silently. Shorten or change the text only if the user asks.
2. For a new text, check the facts first, and give the source of each important claim. Put the conclusion at the start.
3. Follow the writing rules of the user. The user reads the page alone, so explain each term and each name that only this session knows.

## Form

1. Use the styles of the template. Add your own only when the content needs it, and use the color variables, so that the page works in light and dark mode.
2. Start with the summary box. If the page has four or more `<h2>` headings, put the contents list below it, with one link for each `<h2>`. Otherwise remove the list.
3. Use `<mark>` for at most a few sentences, the most important ones. Start a `note warn` with the word "Warning" in the language of the page.
4. For a page in another language, change `lang` in `<html>`, for example to `zh`, and translate "Summary" and "On this page".
5. Choose the form that the content needs: a table for a comparison, a drawing in SVG for a process or a structure, `<details>` for long evidence. Use no decoration without information.
6. A page has no scripts and loads nothing from another place: no `<script>`, no `<link>`, no fonts or pictures from a website, no `<form>`. A link to a website is allowed. Write the path of a local file as text in `<code>`.
7. For a local picture, use `<img src="/full/path.png" alt="what it shows">`. The command puts the picture into the page.
8. The page must be readable on a phone: give a wide table or drawing a `<div class="wide">` around it.
9. In a text, write `<`, `>` and `&` as `&lt;`, `&gt;` and `&amp;`.

## Change a page

The user can ask for changes in the chat below the page. If the user asks you, edit a copy of `~/data/agentic-code/web/pages/<name>` and run `page.py add <file.html> --replace <name>`. "Undo last change" on the page brings the old version back.

Never move a question to a page. Ask it in the chat.
