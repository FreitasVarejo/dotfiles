---
name: to-tickets
description: Break a refined task, or the end of a grilling, into tracer-bullet slices that become freitask tasks (or checklist items) declaring their blocking edges. Use when the front passes 5 checklist items or crosses repos, and the grilling offers it.
disable-model-invocation: false
metadata:
  surfaces: "code"
  upstream: "https://github.com/mattpocock/skills"
  upstream-path: "skills/engineering/to-tickets"
  upstream-commit: "9d775f407fb793553675fbe2c12749c89263825d"
  vendored-at: "2026-11-30"
---

# To Tickets

Break a plan, spec, or conversation into a set of **tickets**: tracer-bullet vertical slices, each declaring the tickets that **block** it. Here a ticket is a freitask task (ADR 0005 in `~/ObsidianVault/projects/workflow-ia/decisoes/`).

The issue tracker is the repo's own: read its `docs/agents/issue-tracker.md` if it was not provided to you.

## Process

### 1. Gather context

Work from whatever is already in the conversation context. If the user passes a reference as an argument, it is a task: read the task file in full.

The source must be a task in Refinada, or the end of a grilling. A source that is not refined goes back to refinement; do not slice it.

### 2. Explore the codebase (optional)

If you have not already explored the codebase, do so to understand the current state of the code. Ticket titles and descriptions should use the project's domain glossary vocabulary, and respect ADRs in the area you're touching.

Look for opportunities to prefactor the code to make the implementation easier. "Make the change easy, then make the easy change."

List the backlog of each destination project (`~/.claude/skills/freitask/scripts/contexto.sh tasks <project>`), so the quiz can spot a duplicate.

### 3. Draft vertical slices

Break the work into **tracer bullet** tickets.

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer
- A completed slice is demoable or verifiable on its own
- Each slice is sized to fit in a single fresh context window
- Any prefactoring should be done first

</vertical-slice-rules>

Give each ticket its **blocking edges**: the other tickets that must complete before it can start. A ticket with no blockers can start immediately.

A slice becomes a task only when it needs its own branch or PR: another repo, another lane, or the sum of checklist items passing 5. Every other slice becomes a `- [ ] slice N — …` item of a task. The result may be a single task. Each task goes to the project whose scope fits it (§1 of the `freitask` skill), and its blocking edges may cross projects.

**Wide refactors are the exception to vertical slicing.** A **wide refactor** is one mechanical change (rename a column, retype a shared symbol) whose **blast radius** fans across the whole codebase, so a single edit breaks thousands of call sites at once and no vertical slice can land green. Don't force it into a tracer bullet; sequence it as **expand–contract**. First expand: add the new form beside the old so nothing breaks. Then migrate the call sites over in batches sized by blast radius (per package, per directory), each batch its own ticket blocked by the expand, keeping CI green batch to batch because the old form still exists. Finally contract: delete the old form once no caller remains, in a ticket blocked by every migrate batch. When even the batches can't stay green alone, keep the sequence but let them share an integration branch that all block a final integrate-and-verify ticket; green is promised only there.

### 4. Quiz the user

Present the proposed breakdown as a numbered list. For each ticket, show:

- **Title**: short descriptive name
- **Blocked by**: which other tickets (if any) must complete first
- **What it delivers**: the end-to-end behaviour this ticket makes work

For each task, show its items and its criterion (`## Pronto quando` in dotfiles, `## Aceite` in bjju-vision, as the destination repo's contract says). Write each body here, ready to be recorded as is. A slice that resembles an active task with no code yet (Não iniciada, Refinando or Refinada) appears as "merge into X?". One that resembles a task with code (Em implementação onward) cannot merge, because its contract is frozen: name X, and the slice stays its own task, blocked by X when it depends on it.

Say where the source goes: when a slice lands in the same project and repo as the source task, the source becomes that slice and keeps its id; otherwise it leaves as `dropped`, described as sliced into the new tasks; when everything fits in one task, the source is that task and gains the items.

Ask the user:

- Does the granularity feel right? (too coarse / too fine)
- Are the blocking edges correct: does each ticket only depend on tickets that genuinely gate it?
- Should any tickets be merged or split further?

Iterate until the user approves the breakdown. The approval counts as the refinement of the new tasks: they are born in Refinada.

### 5. Publish the tickets

Publish the approved tickets through the `freitask` skill (Skill tool with "freitask"), asking for the batch mode and handing over the bodies from the quiz: `~/.claude/skills/freitask/references/fatias.md` says how it opens each task, sets the blocking edges and settles the source.
