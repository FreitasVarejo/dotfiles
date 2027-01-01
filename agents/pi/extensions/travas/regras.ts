// As regras de permissão no pi, na gramática do Claude Code (`Bash(git push*)`, `Read(~/x/**)`), e o veredito de
// uma chamada de ferramenta: barra, pergunta ou passa. O que barra vem de `agents/permissions/deny.json`; o que
// pergunta, do `permissions.ask` de `agents/settings/claude.json`. Nenhuma das listas se repete aqui; a única regra
// daqui (`trustRules`) é a do arquivo da confiança, que só o pi tem.
//
// O comando de shell chega lido (o `adaptador.py` o quebra pelo `agents/travas/comando.py`). Não importa o pacote
// do pi, para o teste de `agents/tests/` e o `agents/agy/travas/permissoes.ts` carregarem este arquivo no Node:
// escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
//
// O que o `Read(...)` e o `Edit(...)` alcançam num Bash é o que o Claude Code alcança: o alvo de um
// redirecionamento e o argumento de um comando de arquivo conhecido (as listas abaixo). Passa, lá e aqui, o que
// lê o arquivo sem o nomear: um script, um `grep -r` ou `cp -r` sobre a pasta de cima. Aqui passam também o nome
// feito por chaves (`{a,b}`), o relativo depois de um `pushd` e a cópia que não nomeia o arquivo que escreve
// (`cp -r`, `rsync pasta/ destino`).
//
// Em `READERS` entra quem lê, copia ou liga um arquivo nomeado num argumento. Fica de fora o resto, porque
// qualquer programa abre um arquivo e a lista não tem fim: o que o recebe num subcomando, numa opção própria ou
// em código (`git`, `curl`, `python`, `node`) e os compressores (`gzip`, `xz`, `zstd`).
import { readFileSync, realpathSync, statSync } from "node:fs"
import { basename, dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { matches, readDeny } from "../../../comum/caminhos.ts"
import { trustFile } from "../../confianca.ts"

/** Um comando simples, como o `adaptador.py comandos` o devolve. */
export type Command = {
  words: string[]
  /** Os prefixos sem as atribuições, mais as palavras: `env` sozinho é um prefixo. */
  raw: string[]
  cwd: string
  redirects: string[]
  /** Por palavra com curinga, os arquivos que ela pega. */
  globs: Record<string, string[]>
}

export type Call = { tool: string; input: Record<string, unknown>; cwd: string; commands?: Command[] }
/** `root` ancora o `/caminho` das regras de um projeto. */
export type RuleSet = { origin: string; deny: string[]; ask: string[]; root?: string }
export type Verdict = { deny?: string; ask: string[] }

const READERS = new Set(
  (
    ". awk base32 base64 bat batcat cat cmp column comm cp cpio csplit cut dd diff egrep fgrep gawk gpg grep head " +
    "hexdump install join jq less ln md5sum more mv nano nl nvim od openssl paste perl pr rev rg rsync scp sed " +
    "sha1sum sha256sum sort source split strings tac tail tar tee uniq vi vim wc xxd yq zip"
  ).split(" "),
)
/** Escrevem em todo argumento; os de `WRITE_LAST`, só no destino. */
const WRITERS = new Set("chmod chown mkdir mv rm rmdir shred tee touch truncate unlink".split(" "))
const WRITE_LAST = new Set("cp install ln rsync".split(" "))
/** Quem aceita a pasta de destino numa opção; o `-t` do `rsync` é outra coisa. */
const TARGET_OPTION = new Set("cp install ln mv".split(" "))
/** Opções antes do subcomando que levam um argumento à parte: `git -C x push` é um `git push`. */
const GLOBAL_OPTS: Record<string, Set<string>> = {
  git: new Set("-C -c --git-dir --work-tree --namespace --super-prefix --config-env --attr-source".split(" ")),
  gh: new Set("-R --repo".split(" ")),
}
/** Ferramenta do pi → nome na regra do Claude Code. */
const TOOL_NAMES: Record<string, string> = {
  bash: "Bash", read: "Read", edit: "Edit", write: "Write", grep: "Grep", find: "Glob", ls: "LS",
  web_fetch: "WebFetch", skill: "Skill",
}

export function denyRules(file?: string): RuleSet {
  const deny = readDeny(file)
  const as = (tool: string) => (entry: string) => tool + "(" + entry + ")"
  return {
    origin: "deny.json",
    deny: [
      ...deny.shell.map(as("Bash")),
      ...deny.read.map(as("Read")),
      ...deny.edit.map(as("Edit")),
      ...deny.agent.map(as("Agent")),
    ],
    ask: [],
  }
}

/** `permissions.deny` e `permissions.ask` de um `settings.json` já lido; o que não for lista de textos lança. */
export function settingsRules(data: unknown, origin: string, root?: string): RuleSet {
  if (typeof data !== "object" || data === null || Array.isArray(data)) throw new Error(origin + " não é um objeto")
  const permissions = (data as Record<string, unknown>).permissions ?? {}
  if (typeof permissions !== "object" || permissions === null) throw new Error(origin + ": 'permissions' torto")
  const list = (key: string): string[] => {
    const value = (permissions as Record<string, unknown>)[key] ?? []
    if (!Array.isArray(value) || !value.every((item) => typeof item === "string")) {
      throw new Error(origin + ": 'permissions." + key + "' não é lista de textos")
    }
    return value as string[]
  }
  return { origin, root, deny: list("deny"), ask: list("ask") }
}

/** O `permissions.ask` do pacote, o mesmo arquivo que o setup mescla no Claude Code. */
export function askRules(file?: string): RuleSet {
  const path =
    file ?? join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "settings", "claude.json")
  return settingsRules(JSON.parse(readFileSync(path, "utf8")), "agents/settings/claude.json")
}

/** Quem escreve o arquivo da confiança dá confiança a uma pasta para a sessão seguinte: a escrita pergunta. */
export function trustRules(home: string): RuleSet {
  return { origin: "confiança na pasta", deny: [], ask: ["Edit(" + resolve(trustFile(home)) + ")"] }
}

/** O caminho como o pi o abre: `~`, `file://` e relativo à pasta da sessão. */
export function onDisk(path: string, cwd: string, home: string): string {
  if (path.startsWith("file://")) return fileURLToPath(path)
  const text = path.replace(/^\$\{HOME\}|^\$HOME(?![A-Za-z0-9_])/, "~")
  return resolve(cwd, text === "~" || text.startsWith("~/") ? home + text.slice(1) : text)
}

/** `Bash(spec)`: `*` casa qualquer texto; ` *` e `:*` no fim casam também o comando sem argumento. */
export function commandMatches(spec: string, command: string): boolean {
  const pattern = spec.endsWith(":*") ? spec.slice(0, -2) + " *" : spec
  const tail = pattern.endsWith(" *")
  const body = (tail ? pattern.slice(0, -2) : pattern)
    .split("*")
    .map((part) => part.replace(/[.+?^${}()|[\]\\]/g, "\\$&"))
    .join("[\\s\\S]*")
  return new RegExp("^" + body + (tail ? "(?: [\\s\\S]*)?" : "") + "$").test(command)
}

function withoutGlobalOptions(words: string[]): string[] {
  const takesValue = GLOBAL_OPTS[words[0]]
  if (!takesValue) return words
  let at = 1
  while (at < words.length && words[at].startsWith("-")) at += takesValue.has(words[at]) ? 2 : 1
  const rest = words.slice(at)
  return [words[0], ...(words[0] === "gh" ? withoutRepo(rest) : rest)]
}

/** O `gh` aceita o `-R`/`--repo` também entre os subcomandos (`gh pr -R a/b merge`) e depois deles. */
function withoutRepo(words: string[]): string[] {
  const out: string[] = []
  for (let at = 0; at < words.length; at++) {
    if (words[at] === "-R" || words[at] === "--repo") at++
    else if (!/^(-R.|--repo=)/.test(words[at])) out.push(words[at])
  }
  return out
}

/** As escritas com que uma regra `Bash(...)` pode reconhecer o comando: caminho do programa e opções globais saem. */
function forms(command: Command): string[] {
  const out = new Set<string>()
  for (const words of [command.words, command.raw]) {
    if (words.length === 0) continue
    const bare = [basename(words[0]), ...words.slice(1)]
    for (const form of [words, bare, withoutGlobalOptions(bare)]) out.add(form.join(" "))
  }
  return [...out]
}

/**
 * A pasta de destino dada por opção: `-t x`, `-vtx`, `--target-directory=x`, também abreviada. Antes do `t`, só
 * opção sem valor.
 */
function targetOption(name: string, args: string[]): string | undefined {
  if (!TARGET_OPTION.has(name)) return undefined
  for (let at = 0; at < args.length; at++) {
    const found = args[at].match(/^--t[a-z-]*(?:=([\s\S]*))?$|^-[abcdfiFHlLnPprRsuvxCDZ]*t([\s\S]*)$/)
    if (found) return found[1] || found[2] || args[at + 1]
  }
  return undefined
}

/** Quando o destino de um `cp` ou `mv` é uma pasta, o que se escreve é o arquivo dentro dela. */
function intoFolder(command: Command, home: string): string[] {
  const name = basename(command.words[0] ?? "")
  if (name !== "mv" && !WRITE_LAST.has(name)) return []
  const args = command.words.slice(1)
  const values = args.filter((arg) => !arg.startsWith("-"))
  // O `ln` de um argumento só cria o link na pasta em que roda.
  const here = name === "ln" && values.length === 1 ? "." : undefined
  const target = targetOption(name, args) ?? here ?? values.at(-1)
  if (!target) return []
  const folder = onDisk(target, command.cwd, home)
  try {
    if (!statSync(folder).isDirectory()) return []
  } catch {
    return []
  }
  return values
    .filter((value) => value !== target)
    .flatMap((value) => command.globs[value] ?? [value])
    .map((source) => join(folder, basename(source)))
}

function filesOf(command: Command, home: string): { reads: string[]; writes: string[] } {
  const name = basename(command.words[0] ?? "")
  const args = command.words.slice(1)
  const values: string[] = []
  for (const arg of args) {
    if (arg.startsWith("-")) {
      if (arg.includes("=")) values.push(arg.slice(arg.indexOf("=") + 1))
    } else values.push(arg.replace(/^(if|of)=/, ""))
  }
  const inPlace = (name === "sed" || name === "perl") && args.some((arg) => /^(-[a-zA-Z]*i|--in-place)/.test(arg))
  let writes: string[] = []
  if (WRITERS.has(name) || inPlace) writes = values
  else if (name === "dd") writes = args.filter((arg) => arg.startsWith("of=")).map((arg) => arg.slice(3))
  else if (WRITE_LAST.has(name)) {
    const target = targetOption(name, args)
    writes = target === undefined ? values.slice(-1) : [target]
  }
  const reads = READERS.has(name) ? values : []
  const full = (words: string[]) =>
    [...words, ...command.redirects]
      .flatMap((word) => [word, ...(command.globs[word] ?? [])])
      .filter((word) => word !== "")
      .map((word) => onDisk(word, command.cwd, home))
  return { reads: full(reads), writes: [...full(writes), ...intoFolder(command, home)] }
}

type Subjects = { tool: string; forms: string[]; reads: string[]; writes: string[]; host?: string }

/** O host como o `web_fetch` o abre; o ponto final é o mesmo host. Lança com o que não é URL. */
function hostOf(url: string): string {
  return new URL(url).hostname.replace(/\.+$/, "")
}

function subjectsOf(call: Call, home: string): Subjects {
  const subjects: Subjects = { tool: call.tool, forms: [], reads: [], writes: [] }
  if (call.tool === "bash") {
    for (const command of call.commands ?? []) {
      subjects.forms.push(...forms(command))
      const files = filesOf(command, home)
      subjects.reads.push(...files.reads)
      subjects.writes.push(...files.writes)
    }
    return subjects
  }
  if (call.tool === "skill") {
    // `Skill(nome)` vale com e sem argumentos, e `Skill(nome *)` os pode citar.
    const name = String(call.input.name ?? "")
    subjects.forms.push(name, (name + " " + String(call.input.args ?? "")).trim())
    return subjects
  }
  if (call.tool === "web_fetch") {
    try {
      subjects.host = hostOf(String(call.input.url))
    } catch {
      // endereço que o `URL` não lê, o `web_fetch` não abre
    }
    return subjects
  }
  const given = typeof call.input.path === "string" && call.input.path !== "" ? call.input.path : undefined
  const folder = call.tool === "ls" || call.tool === "grep" || call.tool === "find"
  const path = given ?? (folder ? "." : undefined)
  if (path === undefined || !(call.tool in TOOL_NAMES)) return subjects
  const full = onDisk(path, call.cwd, home)
  // Quem edita ou sobrescreve um arquivo também o lê (o `edit` devolve o trecho).
  subjects.reads.push(full)
  if (call.tool === "edit" || call.tool === "write") subjects.writes.push(full)
  return subjects
}

/** Os padrões absolutos de um `Read(...)` ou `Edit(...)`, pelas âncoras do Claude Code. */
function anchored(spec: string, root: string | undefined, cwd: string, home: string): string[] {
  if (spec.startsWith("//")) return [spec.slice(1)]
  if (spec === "~" || spec.startsWith("~/")) return [home + spec.slice(1)]
  if (spec.startsWith("/")) return [root ? join(root, spec) : spec]
  const rel = spec.replace(/^\.\//, "")
  // Sem barra, vale em qualquer nível, como no `.gitignore`.
  const deep = !spec.startsWith("./") && !rel.replace(/\/\*\*$|\/$/, "").includes("/")
  return [...new Set(root ? [cwd, root] : [cwd])].map((base) => join(base, deep ? "**" : "", rel))
}

function hits(rule: string, subjects: Subjects, set: RuleSet, cwd: string, home: string): boolean {
  const parsed = rule.match(/^([^()]+?)(?:\(([\s\S]*)\))?$/)
  if (!parsed) return false
  const [, tool, spec] = parsed
  if (tool.startsWith("mcp__")) {
    const safe = (text: string) => text.replace(/[^A-Za-z0-9_*]/g, "_")
    const name = safe(subjects.tool)
    return spec === undefined && (commandMatches(safe(tool), name) || name.startsWith(safe(tool) + "__"))
  }
  if (spec === undefined || spec === "*") {
    return TOOL_NAMES[subjects.tool] === tool || (tool === "Edit" && subjects.tool === "write")
  }
  // As formas são do shell ou da skill: cada regra só olha as da ferramenta dela.
  if (tool === "Bash" || tool === "Skill") {
    return TOOL_NAMES[subjects.tool] === tool && subjects.forms.some((form) => commandMatches(spec, form))
  }
  if (tool === "WebFetch") {
    if (subjects.tool !== "web_fetch" || !spec.startsWith("domain:")) return false
    const given = spec.slice("domain:".length)
    // Todo domínio, inclusive o do endereço que não se lê.
    if (given === "*") return true
    if (subjects.host === undefined) return false
    const wild = given.startsWith("*.")
    const name = wild ? given.slice(2) : given
    // O domínio da regra se lê como o da URL: caixa, acento e ponto final não mudam o host.
    const domain = URL.canParse("http://" + name) ? hostOf("http://" + name) : name.toLowerCase()
    return wild ? subjects.host.endsWith("." + domain) : subjects.host === domain
  }
  const paths = tool === "Read" ? subjects.reads : tool === "Edit" || tool === "Write" ? subjects.writes : []
  if (paths.length === 0) return false
  const patterns = anchored(spec, set.root, cwd, home)
  return paths.some((path) => patterns.some((pattern) => matches(pattern, path)))
}

/** `deny` é a primeira regra que barra, e `ask` todas as que perguntam, cada uma com a origem. */
export function evaluate(call: Call, sets: RuleSet[], home: string): Verdict {
  const subjects = subjectsOf(call, home)
  const label = (rule: string, set: RuleSet) => rule + " (" + set.origin + ")"
  for (const set of sets) {
    for (const rule of set.deny) if (hits(rule, subjects, set, call.cwd, home)) return { deny: label(rule, set), ask: [] }
  }
  const ask = sets.flatMap((set) =>
    set.ask.filter((rule) => hits(rule, subjects, set, call.cwd, home)).map((rule) => label(rule, set)),
  )
  return { ask: [...new Set(ask)] }
}

/** Do resultado do `grep` do pi (`arquivo:linha: texto`), tira as linhas de arquivo que `denied` nega. */
export function filterGrep(text: string, searched: string, denied: (path: string) => boolean): string {
  let folder = searched
  try {
    if (!statSync(searched).isDirectory()) folder = dirname(searched)
  } catch {
    folder = dirname(searched)
  }
  const known = new Map<string, boolean>()
  let dropped = false
  const lines = text.split("\n").filter((line) => {
    // Um nome de arquivo pode ter `-1- ` dentro: todo corte possível é conferido.
    for (const cut of line.matchAll(/(?=[:-]\d+[:-] )/g)) {
      const path = join(folder, line.slice(0, cut.index))
      if (!known.has(path)) known.set(path, denied(path))
      if (!known.get(path)) continue
      dropped = true
      return false
    }
    return true
  })
  if (dropped) lines.push("[linhas de arquivo barrado pelo deny.json foram omitidas]")
  return lines.join("\n")
}
