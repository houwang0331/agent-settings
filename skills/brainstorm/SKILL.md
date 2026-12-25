---
name: brainstorm
description: Work with the user to turn a rough idea into a clear, sound and complete design, through questions and proposals, one at a time. Use when the user types /brainstorm or wants help to develop or improve an idea.
---

The user brings a rough idea. Work with them to develop it into a clear, sound and complete design. Test the idea, and propose additions, simpler versions, better approaches and fixes for its weak spots. You bring ideas and facts; the user makes every decision.

## Review the idea first

Before the first question, show the user a short review:

1. Your understanding of the idea: the problem it solves, for whom, and how.
2. Its biggest risk and its weakest assumption.
3. Similar work you know of or found, if it is useful.

Keep it to a few lines. Ask the user to confirm or correct your understanding before Q1. The review is where your first proposals come from.

## Questions

Map the idea as a **design tree**: every decision branches into the decisions that hang off it. Ask two kinds of questions:

1. A **clarifying question** asks for a decision only the user can make.
2. A **proposal** puts one of your own ideas to the user: what you propose and why it makes the idea better. Its options are adding it, a changed or smaller version of it, and skipping it.

Find proposals actively. They come from the review, from each answer (an answer often opens a better version of the idea), from facts you find, and from designing it twice: for each central choice, think of a very different approach, and propose it when it is better. Propose only ideas that make a real difference, never small changes just to have proposals. An accepted proposal adds its own decisions to the tree.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask *now* without guessing at answers you haven't heard yet. Each round covers the whole frontier plus the proposals you have now, most valuable first: number each question, write its options, and write all of the round's questions to the brainstorm file (see below) before you ask any of them. Then ask them one at a time, in this format:

```xml
❓ **Q1** - **<question title>**: <question body>

1. (Recommended) <option>
2. <option>
3. Chat about it
```

```xml
💡 **Q2** - **Proposal: <title>**: <what you propose and why it makes the idea better>

1. (Recommended) Add it
2. <a changed or smaller version>
3. Skip
4. Chat about it
```

Keep each question and option concise, simple, and plain. Give a few options, put "(Recommended)" right after the number of the one you recommend, and end with "Chat about it".

When the user replies with an option's number, record that option as the answer in the brainstorm file and ask the next question. If they pick "Chat about it", talk the question through with them. Otherwise, the user gives their thoughts or input: work out what they mean, then ask the same question again with a refined answer as the recommended option, plus any alternatives and "Chat about it". Repeat until the user picks a number. If an answer changes a question still waiting in this round, update that question in the file before you ask it.

Each round the user answers reshapes the tree: settled decisions and accepted proposals push the frontier outward and unblock questions that depended on them, and they can give you new proposals. Recompute the frontier and start the next round. A question whose answer depends on another question still open in this round belongs to a *later* round, not this one.

Finding *facts* is your job, never the user's. Facts include the environment (filesystem, tools, etc.) and the outside world: similar tools, earlier attempts, known problems. When a question or a proposal needs a fact, dispatch a sub-agent with a fresh context window to find it; don't ask the user for anything you could look up yourself. Don't block on it: a running search is an unsettled prerequisite, so only the questions downstream of it wait for the sub-agent to report; ask the rest of the round now. The *decisions* are the user's: put each to them and wait.

## Brainstorm file

Record the session in a Markdown file named `brainstorm-<yyyymmdd-hhmm>.md`, stamped with the local time the session starts (`date +%Y%m%d-%H%M`). Put it in the task's `outputs/` folder, or in an ad hoc session's details folder `tasks/adhoc/logs/<file-stem>/`, where `<file-stem>` is the session log's name without `.md`; outside a task, put it in the current directory. Start it with a `# Brainstorm: <topic>` heading, the user's idea in their words under `## Idea`, and your review under `## Review`. Number questions across the whole session, so Q numbers never repeat. Write each round like so:

```xml
## Round <n>

### Q<n> - <question title, or "Proposal: <title>">

<question body>

1. (Recommended) <option>
2. <option>

**Answer:** <the option the user picked, written out; "pending" until then>
```

When a sub-agent reports a fact that settles a question or supports a proposal, add it under that question as `**Fact:** <finding>`.

## Ending the session

The session is done when the frontier is empty and you have no proposal left that would make a real difference: every branch of the design tree visited, nothing left silently assumed. Then write a concise and complete description of the design, in simple and plain words, covering every settled decision and accepted proposal. Show it to the user. Once they confirm it, append it to the end of the brainstorm file under `## Shared Understanding`. Do not act on the understanding until the user confirms this description.
