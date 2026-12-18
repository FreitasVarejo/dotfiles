---
name: escrita-tecnica
description: "The owner's technical writing rules, taken from Google Technical Writing, for text people read: project docs, PR bodies, READMEs, error messages. Use when writing or reviewing such text, and when another writing skill says to apply it."
metadata:
  surfaces: "code"
---

# Technical writing

The rules live in [`rules.md`](rules.md), one per section. Each rule says which
language it applies to (`en`, `pt` or both) and points to the course lesson behind
it; the lesson breaks the tie when a rule reads as ambiguous.

Text an agent reads (a skill, `AGENTS.md`, `CLAUDE.md`) follows
`writing-for-agents` instead of this skill.

## When writing

1. Read all of `rules.md` before the first draft.
2. Write applying the rules for the text's language.
3. Review your own draft with the steps in "When reviewing" and fix every finding
   before handing it over.

## When reviewing

1. Read all of `rules.md`.
2. Run the text through **each** rule for its language, one rule at a time, from
   the start of the text to the end.
3. Return numbered findings. Each one carries the quoted passage, the rule's name,
   the lesson's path and the proposed rewrite.

Done when every rule for the text's language has been applied to the whole text.
A rule with no finding stays out of the list.
