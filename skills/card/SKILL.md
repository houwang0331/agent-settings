---
name: card
description: Show a Markdown file or a picture on the user's local web page. Use only when the user asks to see something on the page.
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/card.py:*)
---

# Show a file on the page

Run `python3 ~/repos/agent-settings/bin/card.py show <file>`. It opens the browser. It takes Markdown files and pictures.

The page already shows every reply, new Markdown files, and the Markdown files and pictures in the `outputs/` folder of each task. Do not add them yourself.

Never move a question to the page. Ask it in the chat.

If the sandbox blocks the command, ask for permission to run it outside the sandbox: it writes to `~/data/agentic-code/cards` and uses a local port.
