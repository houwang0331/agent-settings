---
name: grill
description: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
---

Interview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask *now* without guessing at answers you haven't heard yet. Each round covers the whole frontier: number each question, write its options, and write all of the round's questions to the grill file (see below) before you ask any of them. Then ask them one at a time, in this format:

```xml
❓ **Q1** - **<question title>**: <question body>

1. (Recommended) <option>
2. <option>
3. Chat about it
```

Keep each question and option concise, simple, and plain. Give a few options, put "(Recommended)" right after the number of the one you recommend, and end with "Chat about it".

When the user replies with an option's number, record that option as the answer in the grill file and ask the next question. If they pick "Chat about it", talk the question through with them. Otherwise, the user gives their thoughts or input: work out what they mean, then ask the same question again with a refined answer as the recommended option, plus any alternatives and "Chat about it". Repeat until the user picks a number. If an answer changes a question still waiting in this round, update that question in the file before you ask it.

Each round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and start the next round. A question whose answer depends on another question still open in this round belongs to a *later* round, not this one.

Finding *facts* is your job, never the user's. When a frontier question needs a fact from the environment (filesystem, tools, etc.), dispatch a sub-agent with a fresh context window to find it; don't ask the user for anything you could look up yourself. Don't block on it: a running exploration is an unsettled prerequisite, so only the questions downstream of it wait for the sub-agent to report; ask the rest of the frontier now. The *decisions* are the user's: put each to them and wait.

## Grill file

Record the session in a Markdown file named `grill-<yyyymmdd-hhmm>.md`, stamped with the local time the session starts (`date +%Y%m%d-%H%M`). Put it in the task's `outputs/` folder, or in an ad hoc session's details folder `tasks/adhoc/logs/<file-stem>/`, where `<file-stem>` is the session log's name without `.md`; outside a task, put it in the current directory. Start it with a `# Grill: <topic>` heading. Number questions across the whole session, so Q numbers never repeat. Write each round like so:

```xml
## Round <n>

### Q<n> - <question title>

<question body>

1. (Recommended) <option>
2. <option>

**Answer:** <the option the user picked, written out; "pending" until then>
```

When a sub-agent reports a fact that settles a question, add it under that question as `**Fact:** <finding>`.

## Ending the session

The session is done when the frontier is empty: every branch of the design tree visited, nothing left silently assumed. Then write a concise and complete description of the shared understanding in simple and plain words, covering every settled decision. Show it to the user. Once they confirm it, append it to the end of the grill file under `## Shared Understanding`. Do not act on the understanding until the user confirms this description.
