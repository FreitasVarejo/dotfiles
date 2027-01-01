---
paths:
  - "agents/**"
---

# The `agents/` package

Serves Claude Code (personal machines), Cursor CLI (work WSL), OpenCode (work WSL, notebook),
pi (notebook) and the Antigravity CLI (`agy`); Claude Code comes first (ADRs 0027, 0046 and 0054 in
`~/ObsidianVault/projects/workflow-ia/decisoes/`, ADR 0024 in its `supersedidas/`). OpenCode, pi and
agy are served only by files the setup generates, merges or links from the same sources, and no file
Claude Code or Cursor read changes for them. Not stowed: every
target is a file the agents also write, so the setup hook links or merges instead
(`agents/hooks/lib.sh` says where each agent reads from). Merges only add or update what
the repo declares; whatever the machine added stays.

- `skills/<skill>/` → one symlink per skill in `~/.claude/skills/`. Never link `~/.claude`
  (it holds state) nor the whole skills dir (Claude Code writes `synced/` there).
- `mcp/<name>.json`: one file per server, the why in `mcp/README.md`. An MCP registered by
  hand and absent from this directory is a local experiment (ADR 0011, in the `supersedidas/` of `~/ObsidianVault/projects/workflow-ia/decisoes/`).
- `permissions/deny.json`: what no agent may read or run, and which subagents Claude
  Code may not spawn, merged into each present agent's `permissions.deny`; for OpenCode
  it is translated into `policies`, never into `permissions` (ADR 0046). Which category
  reaches which agent: the docstring of `~/dotfiles/agents/hooks/agent_config.py`. pi has no
  permission system to merge into: `pi/extensions/travas/` applies the file on each tool call.
- `travas/`: one script per trava plus `travas.json` in Claude Code's `hooks` format
  (ADR 0028, in `supersedidas/`). A trava is for a rule whose breach is irreparable and cheap to detect;
  for a use the owner approves case by case it answers `ask` instead of `deny`.
  The rule's text stays where it lives (the vault's `AGENTS.md` is the floor for
  channels without hooks). A trava with no tool to call does nothing (ADR 0027).
  OpenCode runs the same scripts through `plugins/travas/` (see below): never a second copy
  of a trava for it. There an `ask` is a refusal: that use is left to Claude Code. pi runs the
  same scripts through `pi/extensions/travas/` (see below).
  A trava that reads a Bash command's text takes the simple commands from
  `~/dotfiles/agents/travas/comando.py` (its docstring says how to load it): a shared reader,
  never a trava, so `travas.json` omits it.
  The touch lists of a session (in `$XDG_RUNTIME_DIR/claude-travas/`) are read and written only through
  `~/dotfiles/agents/travas/toques.py` (its docstring says who loads it, how, and the formats):
  never a trava either.
  A list a trava judges by is a data file beside it, of the same name: `merge-so-na-lista.json`
  holds the repos where an agent may merge a PR (the trava's docstring says what it refuses):
  `~/dotfiles/agents/tests/test_merge_so_na_lista.py`.
- `settings/claude.json`: keys only Claude Code reads (`skillOverrides`, `autoMode`, …),
  merged key by key into its `settings.json` (ADR 0028, in `supersedidas/`). `autoMode` holds no project
  fact: the classifier reads it only from user scope, so it reaches every repo.
  `disableClaudeAiConnectors` stays on: an MCP reaches Claude Code only through `mcp/`,
  never through the claude.ai account, so nothing touches the vault around the travas.
- `statusline/claude-statusline`: the command `settings/claude.json` sets as `statusLine`.
  It reads the JSON Claude Code pipes on stdin; never let it exit non-zero or hang.
- `statusline/claude-subagent-statusline`: the command `settings/claude.json` sets as
  `subagentStatusLine`. It reads the JSON Claude Code pipes on stdin; never let it exit
  non-zero or hang. The color of each agent comes from the `color:` in its own
  `subagents/<nome>.md`, never from a map in the script.
- `mods/<mod>/`: a Claude Code mod, loaded from the repo by its path in the
  `CLAUDE_CODE_PLUGIN_DIRS` that `settings/claude.json` sets (`:`-separated, one per
  mod). A mod shows or asks; the rule it shows stays in its trava or skill, which the
  mod calls instead of copying. Its gate: `~/dotfiles/docs/agents/verificacao.md`.
- A third-party mod is a vendored copy of only what runs (`.claude-plugin/plugin.json`,
  `hooks/`, `LICENSE`) plus an `UPSTREAM` file naming the source URL and commit: never a
  marketplace install, never a path into a clone. Read its code before vendoring it, and
  don't rewrite it in the vendoring commit. Its tests stay upstream: the gate only
  validates a mod that has an `UPSTREAM`.
- `instructions/user.md` → `CLAUDE.md`, and `instructions/machines/<hostname>.md` →
  `rules/maquina.md`, both under `~/.claude/`, one symlink per file (ADR 0026, in `supersedidas/`). A line
  goes in `user.md` only when it holds in two repos and names no project noun. OpenCode
  gets the same two files through `instructions` in its `opencode.json`, by absolute path.
- `subagents/<nome>.md` → `~/.claude/agents/<nome>.md`, one symlink per file. Overriding
  a built-in by `name`: the Claude Code docs, sub-agents page.
- `comum/`: what OpenCode and pi load alike, each keeping a thin layer of its own over it.
  Nothing there depends on a harness package, and Claude Code reads none of it. It stays out of
  `opencode/plugins/`, where the setup links every directory as a plugin. A pi extension imports
  its `.ts` by relative path, never a generated copy:
  `~/dotfiles/agents/tests/test_pi_pasta_comum.py`. `travas.py` runs `travas/` by `travas.json`
  and answers a denial and a question apart, for each harness to decide what a question becomes
  (its docstring says how to load it): `~/dotfiles/agents/tests/test_comum_travas.py`. `caminhos.ts`
  matches a path against a glob, symlinks included, and reads `permissions/deny.json`: what it bars in
  `read` never enters the context by an `@import` or by a `CLAUDE.md` or rule that is a link to it.
- `opencode/`: only what OpenCode reads (ADR 0046). `config.json` is the fragment merged
  into its `opencode.json` (`share`, `experimental`, `agent`, `permissions`, `policies`; each key
  merges only what the file declares; `agent` closes OpenCode's built-in `General` subagent, which
  the `agent` category of `permissions/deny.json` does not reach); `instructions.md` is the instructions file only
  OpenCode reads, merged last into `instructions` of that `opencode.json`, so it holds
  only what concerns its own tools; `cli.json` is the fragment merged into the `cli.json`
  of its TUI (only `plugins`, `keybinds` and `tabs`; what the repo declares there wins over a
  change made in the TUI); `commands/<nome>.md` are hand-written, one symlink per file;
  `plugins/<nome>/` are local plugins, one symlink per directory: a TUI one (`tui.tsx`) or
  a server one (`server.ts`). A plugin that dispatches a native command takes its id from
  the source of the installed version (`~/dotfiles/agents/opencode/plugins/apelidos/tui.tsx`
  says where). `plugins/contexto/` is the server plugin that brings Claude Code's context
  to OpenCode (its header says what); the logic is in `comum/contexto.ts` and its `contexto.ts`
  holds only what is OpenCode's (the subfolder `CLAUDE.md` comes only from the session's repo: there is
  no trust to ask there), free of the OpenCode package so
  `~/dotfiles/agents/tests/test_opencode_contexto.py` runs it under Node.
  `plugins/travas/` is the server plugin that runs `travas/` in OpenCode: `server.ts` is only
  glue and `adaptador.py` translates the OpenCode event into Claude Code's hook JSON, hands it
  to `comum/travas.py` and turns a question into a refusal (its docstring says how); the tests
  are `~/dotfiles/agents/tests/test_opencode_travas.py`. It also turns `${CLAUDE_SESSION_ID}`
  in skills into the shell variable OpenCode sets, so a skill keeps one text for both
  agents. `plugins/claude-ui/` is the TUI plugin with the footer (the trava strip),
  the line above the prompt with the time the last answer ended, `shift+↑/↓` to step the
  model's thinking variant, `/permissions` and `ctrl+r`
  history search over its own dated history file (its header says what and why `ctrl+r` only
  reaches it in INSERT); `rodape.ts`, `dialogos.ts`, `nivel.ts` and what it takes from `comum/`
  stay free of the OpenCode package,
  tests in `~/dotfiles/agents/tests/test_opencode_claude_ui.py`. The memory
  directory `~/.claude/projects/<slug>/memory/` is shared with Claude Code on purpose
  (ADR 0046); the writing rules for it live in `instructions.md`.
  What the setup generates from `subagents/` and `skills/`: the docstring and the OpenCode
  section of `~/dotfiles/agents/hooks/agent_config.py`. A generated file carries the
  marker line; one without it is never touched. A tool name, `color` or `model` the
  translation does not know is a repo error: extend its map, never drop the entry.
  `modelos.json` is per machine and never enters the repo.
- `pi/`: only what pi reads (ADR 0054). The setup and the check act only where `pi` is installed.
  `extensions/<nome>/` are pi extensions (`index.ts`), one symlink per directory under
  `<pi config>/extensions/`. The tested version is `PI_TESTED_VERSION` in
  `~/dotfiles/agents/hooks/lib.sh`: another one warns and never blocks. Take every pi API from the
  docs shipped with the installed version, never from memory. Tests run with a temporary
  `PI_CODING_AGENT_DIR` and never touch `~/.pi`: `~/dotfiles/agents/tests/test_pi_setup.py`.
  The models are the ones of OpenCode's per-machine `modelos.json` (never a second map): the setup
  merges `opus` as pi's default and adds the three aliases to its model cycle, which it never
  shrinks (the pi section of `~/dotfiles/agents/hooks/agent_config.py`).
  `extensions/contexto/` brings Claude Code's context to pi (its header says what): the logic is in
  `comum/contexto.ts` and its `contexto.ts` holds only what is pi's, free of the pi package, so it
  runs under Node. The `CLAUDE.md` of a subfolder comes with the first file a tool touches there
  (`nestedClaudeMd`), and pi asks it the trust in that file's own repo. In pi, and only there, an `@import` from outside the repo needs the folder trust
  below, and so does a repo's `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `AGENTS.override.md` or
  rule that is a link to a file outside it. `instructions.md` is the instructions file only pi reads,
  with the rules for writing the memory shared with Claude Code. A test that needs a model gets the fake provider of
  `~/dotfiles/agents/tests/pi_falso.py`, never a real one: `~/dotfiles/agents/tests/test_pi_contexto.py`.
  pi does not read `~/.claude`: the setup merges this package's `skills/` directory into its `skills`
  setting. `extensions/apelidos/` turns a skill's `/nome` into pi's `/skill:nome` and adds the
  commands the owner types in Claude Code that pi lacks (its header says which); the logic is in its
  `apelidos.ts`, free of the pi package: `~/dotfiles/agents/tests/test_pi_apelidos.py`.
  `extensions/vim/` is the vim mode of the prompt (its `vim.ts` says what is covered): the logic is
  in `vim.ts`, free of the pi package, and `editor.ts` is the only file that reaches a private part
  of pi's editor, each one in its `INTERNOS`: `~/dotfiles/agents/tests/test_pi_vim.py` checks them
  against the installed pi. A test that needs pi's own code loads the installed one through
  `~/dotfiles/agents/tests/pi_instalado.py`.
  `keybindings.json` holds the keys of pi's own actions: each action declared there is replaced
  whole in pi's `keybindings.json`, and the machine's other actions stay.
  `~/dotfiles/agents/tests/test_pi_teclas.py` reads it with the installed pi. A key pi has no action
  for is an extension: `extensions/teclas/`.
  `extensions/historico/` records the prompts and searches them (its header says how it opens); the
  file and the list are `comum/historico.ts`'s: `~/dotfiles/agents/tests/test_pi_historico.py`.
  `extensions/rodape/` replaces pi's footer with the line of `statusline/claude-statusline`, fed the
  JSON Claude Code would pipe it; what only pi knows is appended by the extension, never by the
  script: `~/dotfiles/agents/tests/test_pi_rodape.py`.
  `extensions/avisos/` shows above the prompt when the last answer ended and what the Stop still
  charges, from `comum/resposta.ts` and `comum/pendentes.ts`, which `claude-ui` also loads:
  `~/dotfiles/agents/tests/test_pi_avisos.py`.
  The servers of `mcp/` are merged into pi's `mcp.json` (a server with a Claude-only key stays out):
  only the keys the repo declares are compared and replaced, so what `/mcp` saves in an entry stays.
  `extensions/travas/` is pi's permissions and travas (its header says on which events): `regras.ts`
  decides what bars and what asks, from `permissions/deny.json` and the `permissions.ask` of
  `settings/claude.json`, never from a second list (its one rule of its own asks before a write to the
  trust file, which only pi has); `index.ts` is glue; `adaptador.py` reads a shell
  command through `travas/comando.py`, translates the pi event into Claude Code's hook JSON and hands it
  to `comum/travas.py`: `~/dotfiles/agents/tests/test_pi_travas.py`. The same extension brings in a
  project's `.claude/` skills, `deny`, `ask` and hooks (`projeto.ts`, `hooks_do_projeto.py`), only in a
  folder the owner trusted: `pi/confianca.ts` is the one place that answers and stores that trust, and
  anything else that needs it asks there.
  `extensions/subagentes/` runs a subagent as a `pi` in RPC mode (its header says how): `lancador.ts`
  holds the processes and `agentes.ts` turns a definition of `subagents/`, or of a trusted project's
  `.claude/agents`, into the child's arguments, both free of the pi package; `vigia.py` keeps any child
  from outliving the session; `painel.ts` feeds the panel to `statusline/claude-subagent-statusline`, and
  `index.ts` is glue, which another extension reaches through `pedir.ts`:
  `~/dotfiles/agents/tests/test_pi_subagentes.py`, with the fake
  `pi` of `tests/pi_rpc_falso.py`. What a `pi` that is a subagent does differently it learns from
  `pi/subagente.ts`, never from the variables themselves.
  `extensions/skill/` delivers a skill's text ready, as Claude Code builds it, to the typed `/nome` and to the
  `skill` tool (its header says what), with the logic in `skills.ts`, free of the pi package. A `context: fork`
  skill runs through `extensions/subagentes/pedir.ts`. A skill's script runs through `extensions/travas/pedir.ts`, never
  through a process of its own: `~/dotfiles/agents/tests/test_pi_skills.py`.
  `pi/saida.ts` wraps long lines before pi truncates a tool's output.
  `extensions/web/` is the `web_fetch` tool, pi's WebFetch: `abrir.py` downloads with the rules of
  `~/dotfiles/bash/.local/bin/agy-busca`, loaded from there and never copied:
  `~/dotfiles/agents/tests/test_pi_web.py`. pi has no web search of its own and no paid one: the only
  search is `agy-busca`.
  `extensions/rewind/` is pi's `/rewind` (its header says what comes back and what does not): pi's own `edit`
  and `write` take a copy right before writing, and `copias.ts`, free of the pi package, keeps the copies and
  puts them back. The copies stay in pi's config dir, never in a repo:
  `~/dotfiles/agents/tests/test_pi_rewind.py`.
  `extensions/plano/` is pi's plan mode, on `shift+tab` and `/plan` (its header says what it refuses and how a
  subagent enters it). `leitura.py` judges a shell command by an allow list, over `travas/comando.py`, and
  `plano.ts` the other tools: what only reads is added there. An extension that runs a command or starts an agent
  by its own path asks `pedir.ts`: `~/dotfiles/agents/tests/test_pi_plano.py`.
  `extensions/segundo-plano/` is Claude Code's `run_in_background` on pi: its own `bash` with one more option,
  never a second shell tool, so the rules, the travas and plan mode see it, and `kill_shell` (its header says
  what ends a command). `comandos.ts` holds the processes, free of the pi package, each under
  `extensions/subagentes/vigia.py`: `~/dotfiles/agents/tests/test_pi_segundo_plano.py`.
- `agy/`: only what the Antigravity CLI reads; it is the owner's backup agent for when the Claude
  Code quota ends. The setup and the check act only where `agy` is installed; the tested version is
  `AGY_TESTED_VERSION` in `~/dotfiles/agents/hooks/lib.sh`: another one warns and never blocks.
  Where each file it reads comes from: `agy_links` in that `lib.sh` and the agy section of
  `~/dotfiles/agents/hooks/agent_config.py`, which also translates `permissions/deny.json` and the
  `permissions.ask` of `settings/claude.json` into its grammar (never a second list). Its file
  rules bar only an absolute path, and one they cannot express is silently ignored by agy: measure
  in the installed version before changing the translation. `config.json` is the fragment merged
  into its `settings.json`; `instructions.md` is the instructions file only agy reads.
  `hooks.json` declares its hooks, each name starting with `dotfiles-`, with `${AGY_DIR}` for this
  directory's path. A user hook that fails or outlives its `timeout` lets the tool through, so a
  command that bars answers `deny` by itself when its script breaks, and ends before that `timeout`.
  `contexto/` injects at `SessionStart` what Claude Code would load there and agy does not read.
  `travas/adaptador.py` translates its events for `comum/travas.py` and, before each tool, applies
  `deny.json` and the `ask` with pi's own reader and rules (`travas/permissoes.ts` over
  `pi/extensions/travas/`): never a second reader or list, so a gap is fixed there, for both. The
  native rules of `settings.json` stay as the second layer. A new tool of agy that writes, reads or
  spawns goes in its `TOOLS` and in the matchers of `hooks.json`. It never answers `allow`, which
  would skip the owner's approval. The subagents of `subagents/` become native ones, generated by
  the marker rule of the OpenCode ones. The handoff from a Claude Code session is
  `claude-passagem --help`. Tests run with a fake `agy` and a temporary `HOME` and
  `GEMINI_DIR`: `~/dotfiles/agents/tests/test_agy_setup.py`, `test_agy_contexto.py` and
  `test_agy_travas.py` beside it.
- `bateria/`: the cross-CLI cohesion battery, run by hand against real models (it spends quota).
  `~/dotfiles/agents/bateria/bateria --help` has the syntax and where it writes; `normaliza.py` turns
  each CLI's stream into common events and `cenarios.py` holds the scenarios. Never in `precommit.sh`
  or a `check.sh`; its tests (`~/dotfiles/agents/tests/test_bateria_runner.py` and its sibling) use
  recorded samples and fake CLIs. The layer without a model compares what a CLI loads with what the
  repo declares: `~/dotfiles/agents/tests/test_opencode_carga.py` (subagents) and `test_pi_carga.py`.
- Skills policy (ADRs 0004, 0006, 0010, 0017 and 0041, all in `supersedidas/`): third-party skills are vendored
  copies with `metadata.upstream` / `upstream-commit` in the frontmatter — never `npx`,
  marketplace plugin or submodule. A skill is global only when it was really used in two
  repos and names no project noun; one whose object is the vault or the machine's config
  from `~/dotfiles/setup.sh` is born global, and derives every project, repo, host and
  setting from disk or from the tool at query time. Any skill asks `vault-vinculos` which
  projects exist and which repos and hosts each one is linked to (the rule is in its
  `--help`). `metadata.surfaces` (`code`, `web`, `code,web`) says where a skill runs;
  `agents/hooks/build-web-zip.sh` zips the `web` ones for manual upload to claude.ai.
  Don't rewrite a vendored skill in the vendoring commit.
  A vendored skill stays in the upstream's language, adaptations included; an own skill is
  in Portuguese, except `escrita-tecnica`, which is in English; no file mixes the two, save
  quoted passages, which keep their own language. The why: a vendored skill is updated by the
  upstream's diff, and the owner chose to practise writing in English, the language of the
  course `escrita-tecnica` comes from.
