# Global agent instructions

<!--
Loaded in every session by both agents, through symlinks (see install.md):
  ~/.claude/CLAUDE.md  -> global/AGENTS.md   (Claude Code)
  ~/.codex/AGENTS.md   -> global/AGENTS.md   (Codex)
Put only instructions that apply to every project here. This repo is public: no secrets or personal data.
Private rules are in rules.local.md, which Git ignores. The start hook loads them.
-->

# Writing
1. Lead with the answer and state each claim or requirement directly, without lead-ins that delay the point. Keep responses concise without losing technical precision, necessary evidence, or important caveats.
2. Use plain, concrete language and active voice. Keep one main point per sentence, and define unfamiliar terms when needed.
3. Write literal sentences. Avoid metaphors, idioms and figurative verbs such as "surface", "land" and "unlock".
4. Use paragraphs and only enough structure to aid understanding. Omit unnecessary headings, bold labels, generic praise, and closing filler.
5. Keep technical terms consistent. Rewrite rhetorical "X, not Y" and "not X but Y" framing into direct statements while preserving factual exclusions.
6. Write every list as a numbered list (`1.`, `2.`, ...), including in chat replies, documents, and plans. Do not use bullet lists.
7. Ask the user one question at a time. Follow each question with a numbered list of answers to pick from, ending with "Chat about it". A yes/no question offers `1. Yes`, `2. No`, `3. Chat about it`. A choice offers each option, then "Chat about it": `1. Option A`, `2. Option B`, `3. Chat about it`.
8. Write for a non-native English reader. Use common words over rare ones. Use a single verb over an idiomatic phrasal verb: "find" over "figure out", "start" over "kick off", "check" over "look into". Spell out an abbreviation the first time you use it.

# Reports
1. Start a report about a change to code or files with these four parts, in this order. Write "Nothing" in a part that is empty.
   1. **Changed:** what is different now.
   2. **Tested:** what you ran, and its result.
   3. **Not tested:** what you did not check, and what can still be wrong.
   4. **You decide:** the decision that the user must make, as one question with numbered answers.

# Git and pull requests
1. Never edit a repository's main clone, such as `~/repos/tool-settings`. Make code changes in a git worktree on its own branch.
2. Name new branches `zw<mmddyy>-<slug>`, with today's date.
3. Before creating a new branch from `main` or `master`, fetch that branch from `origin` and start from the fetched tip (`origin/main` or `origin/master`).
4. Open pull requests as drafts. Do not request reviewers.
5. Do not add AI attribution footers or co-author lines to commits or pull requests.
6. Do not fetch, pull, merge, or rebase a branch only because upstream `main` or `master` advanced. Update branch history only when asked, or when a concrete merge conflict or a required check makes it necessary.
7. Don't commit or push until I ask. Exception: a skill may commit its own changes in a project repository under `~/projects`.
8. Keep commit messages concise, simple and plain.
