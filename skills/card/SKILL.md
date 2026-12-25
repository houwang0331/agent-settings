---
name: card
description: Show a Markdown file on the user's local web page, or ask a question there with pictures. Use only when the user asks to see something on the page or on a card.
allowed-tools: Bash(python3 ~/repos/agent-settings/bin/card.py:*)
---

# Show a Markdown file

Run `python3 ~/repos/agent-settings/bin/card.py show <file.md>`. It opens the browser. The page already shows every reply, and a hook adds new Markdown files, so do not add them yourself.

Never move a short question to the page. Questions of `grill` stay in the chat.

# Show a card

1. A card asks the user one question. Use it when the user must compare pictures or drawings. Do not use a card for progress updates.
2. Write the card.
   1. `title`: one sentence. The title is the question.
   2. `body`: Markdown (paragraphs, lists, `code`, code blocks, bold). Start with what you found or recommend, then the evidence. The user must be able to decide without opening the chat.
   3. `actions`: 2 or 3 choices. Each `label` says what happens, and each `detail` says what the user gets and gives up. Mark the one you recommend with `"default": true`. Do not add "Chat about it", "Other" or "Cancel": the page adds "Chat about it" and a text field.
   4. `images`: absolute paths with a caption. A visible change has a `Before` and an `After` picture.
   5. `html`: only for a drawing that text and pictures cannot show. It cannot load anything from the network. Use colors that are readable on a light and a dark page.
3. Ask one question per card, and wait for its answer before the next card.
4. Never put a secret on a card.

```bash
python3 ~/repos/agent-settings/bin/card.py ask <<'JSON'
{"title": "Which export format should new decks use?",
 "body": "I recommend format B. It is 40% smaller in the three decks that I tested.",
 "actions": [
   {"id": "b", "label": "Use format B", "detail": "Smaller files. Old decks need one conversion.", "default": true},
   {"id": "a", "label": "Keep format A", "detail": "No conversion. Files stay large."}]}
JSON
```

## Wait for the answer

1. Tell the user in one short sentence that a card is waiting.
2. In Claude Code, run `ask` with `run_in_background`, then end your turn. You continue when the command ends; read its output.
3. In Codex, run `ask --wait 540` in the foreground. If it prints `NO ANSWER YET`, run `card.py wait <id> --wait 540`.
4. If the sandbox blocks the command, ask for permission to run it outside the sandbox: it writes to `~/data/agentic-code/cards` and uses a local port.

## Read the answer

1. `CARD ANSWER <id>: {...}` holds the user's `choice` and `words`. Follow the words as you follow a message in the chat. If they change the choice, the words win.
2. `"choice": "chat"` means that the user chose none of the actions. Continue in the chat, and start from the words if there are any.
3. If the user answers in the chat while the card is open, run `card.py close <id> "answered in the chat"`.
4. If the user says "read card <id>", run `card.py wait <id>`.
