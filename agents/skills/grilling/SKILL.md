---
name: grilling
description: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
metadata:
  surfaces: "code,web"
  upstream: "https://github.com/mattpocock/skills"
  upstream-path: "skills/productivity/grilling"
  upstream-commit: "abeeaf95660ba9e8b7c753eb38f441ca707a8823"
  vendored-at: "2026-11-19"
---

Interview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask _now_ without guessing at answers you haven't heard yet. A round asks at most **five** questions: number each one and give your recommended answer. When the frontier holds more than five, ask the five that unblock the most decisions downstream, and close the round saying how many open questions stay on the frontier (assumed decisions are settled and not counted). Then wait for the user's answers before the next round.

A frontier decision that is cheap to reverse and has a clear recommendation takes no question. List it after the questions under **Assuming unless vetoed**, one line each with what you assume, and treat it as settled unless the user vetoes it. It does not count toward the five.

Format a round like so (drop the last two parts when they are empty):

```
❓ **Q1** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>

---

❓ **Q2** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>

---

**Assuming unless vetoed:**
- <what you assume, one line>

<N> decisions stay on the frontier.
```

Word each question so "yes" accepts your recommended answer.

Each round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

Finding _facts_ is your job, never the user's. When a frontier question needs a fact from the environment (filesystem, tools, etc.), dispatch a sub-agent with a fresh context window to find it; don't ask the user for anything you could look up yourself. Don't block on it: a running exploration is an unsettled prerequisite, so only the questions downstream of it wait for the sub-agent to report; fill the round from the rest of the frontier now. The _decisions_ are the user's: put each to them and wait.

Some questions the user has to **see** to answer: the choice turns on layout, colour, motion or interaction, or on how parts connect (modules, data flow, states, boundaries). Show before you ask: the current state beside each option, labelled with the letters the question uses, as a visual linked at the top of the question body. In Claude Code the link is always an Artifact, which also carries a diagram or screenshot saved as a file: the user may be on another device, where a local path opens nothing. There, the Skill tool with "prototype" compares interface options, and the Skill tool with "diagrama-de-arquitetura", given the question, draws a structure. Finish the visual first, then send the round whole, text questions included: it is ready when every question the user has to see carries its link.

The session is done when the frontier is empty: every branch of the design tree visited, nothing left silently assumed. Do not act on it until the user confirms you have reached a shared understanding.

If the shared understanding is work still to be done, offer to record it as a task (Skill tool with "freitask"). When the result passes 5 checklist items or crosses repos, and only in Claude Code, offer to slice it with to-tickets instead (Skill tool with "to-tickets"). Open either only after the user says yes.
