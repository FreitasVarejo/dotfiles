// O contexto do Claude Code montado para os outros harnesses, sem depender de nenhum: só `node:` e o disco.
// O OpenCode (`agents/opencode/plugins/contexto/`) e o pi importam daqui, e o teste de `agents/tests/`
// o carrega no Node. Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
//
// O que o Claude Code carrega sozinho e eles não:
// - regras de `.claude/rules/*.md` com `paths:`, quando um arquivo casa;
// - a memória de `~/.claude/projects/<slug>/memory/`;
// - o `CLAUDE.md` com `@imports`, menos o import de um `AGENTS.md` que o harness já lê sozinho;
// - o `CLAUDE.local.md` ao lado de cada `CLAUDE.md`, logo depois dele e com os mesmos `@imports`: é onde
//   os ponteiros pessoais de um repo cujo `AGENTS.md` é do time moram, fora do git. Como no Claude Code,
//   só o da pasta da cadeia: num worktree o arquivo não existe (está fora do git) e não se busca no clone principal;
// - os dois de uma subpasta, quando uma ferramenta de arquivo toca algo nela (`nestedClaudeMd`).
//
// O que o `deny.json` barra em `read` não entra nunca: nem por `@import`, nem como `CLAUDE.md` ou regra que é
// link para lá. No pi, o `@import` de fora do repo, e o `CLAUDE.md`, o `AGENTS.md` ou a regra de um repo que é link
// para fora dele, ainda dependem da confiança na pasta (`ImportGate` e `linkedOutside`).
import { createHash } from "node:crypto"
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join, relative, resolve, sep } from "node:path"
import { globToRegExp, inside, readDenied, realDeep, realOr } from "./caminhos.ts"

export { globToRegExp, inside, realOr }

/** Uma peça de contexto. A chave é `[a-z0-9][a-z0-9._-]*`, o que o `instructions.entry` do OpenCode aceita. */
export type Entry = { key: string; value: string }

/** Teto do OpenCode por entrada é 256 KiB; fica abaixo, com folga para o JSON. */
const MAX_BYTES = 200_000
/** Teto do Claude Code para o `MEMORY.md` carregado na partida. */
const MEMORY_MAX_LINES = 200
/** Cadeia de `@imports`: o `CLAUDE.md` é o nível 0, o mesmo limite do Claude Code. */
const MAX_IMPORT_DEPTH = 5

export function readText(file: string): string | undefined {
  try {
    return statSync(file).isFile() ? readFileSync(file, "utf8") : undefined
  } catch {
    return undefined
  }
}

export function isDir(path: string): boolean {
  try {
    return statSync(path).isDirectory()
  } catch {
    return false
  }
}

/** Sem ler o conteúdo: o alvo de um import se confere antes de abrir. */
function isFile(path: string): boolean {
  try {
    return statSync(path).isFile()
  } catch {
    return false
  }
}

/** O arquivo de instrução pode ser lido: o `deny.json` não o nega e, sem conferir, só o que não é link. */
export function readable(file: string, home: string): boolean {
  const denied = readDenied(file, home)
  return denied === "nao" || (denied === "erro" && realOr(file) === resolve(file))
}

export function capBytes(text: string, note: string): string {
  if (Buffer.byteLength(text, "utf8") <= MAX_BYTES) return text
  return Buffer.from(text, "utf8").subarray(0, MAX_BYTES).toString("utf8") + "\n\n[" + note + "]"
}

/** Chave de entrada a partir de um caminho ou nome: minúsculas, só `[a-z0-9._-]`, começando por alfanumérico. */
export function keyOf(prefix: string, name: string): string {
  const body = name.toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^[-._]+|[-._]+$/g, "")
  return body ? prefix + "-" + body : prefix
}

// ---------------------------------------------------------------------------------------------
// Projeto e memória

export type Project = {
  /** A raiz da cópia de trabalho: onde estão `.claude/rules/` e o `CLAUDE.md` do projeto. */
  root: string
  /** A raiz do repo principal: um worktree usa a memória do repo de onde saiu. */
  canonical: string
}

/** Sobe de `dir` até achar `.git` (pasta ou arquivo de worktree). Sem git, o projeto é a própria pasta. */
export function findProject(dir: string): Project {
  for (let current = resolve(dir); ; current = dirname(current)) {
    const git = join(current, ".git")
    if (existsSync(git)) return { root: current, canonical: canonicalOf(current, git) }
    if (dirname(current) === current) return { root: resolve(dir), canonical: resolve(dir) }
  }
}

/**
 * A pasta que vale como o repo de `dir` para uma sessão em `cwd`: a raiz do git dela ou, sem git nenhum, a pasta
 * da sessão quando `dir` está abaixo dela.
 */
export function repoOf(dir: string, cwd: string): string {
  const { root } = findProject(dir)
  return existsSync(join(root, ".git")) || !inside(resolve(cwd), resolve(dir)) ? root : resolve(cwd)
}

function canonicalOf(root: string, git: string): string {
  const text = isDir(git) ? undefined : readText(git)
  const gitdir = text?.match(/^gitdir:\s*(.+?)\s*$/m)?.[1]
  const linked = gitdir ? resolve(root, gitdir).match(/^(.*)[\\/]\.git[\\/]worktrees[\\/][^\\/]+$/) : null
  return linked ? linked[1] : root
}

/** O nome da pasta de projeto do Claude Code: todo caractere fora de `[A-Za-z0-9]` vira `-`. */
export function projectSlug(path: string): string {
  return path.replace(/[^a-zA-Z0-9]/g, "-")
}

export function memoryDir(home: string, project: Project): string {
  return join(home, ".claude", "projects", projectSlug(project.canonical), "memory")
}

/** A entrada `memoria`: o diretório (para o modelo gravar) e o `MEMORY.md` se houver. Sempre existe. */
export function memoryEntry(dir: string, home: string): Entry {
  const shown = dir.startsWith(home + sep) ? "~" + dir.slice(home.length) : dir
  const index = readText(join(dir, "MEMORY.md"))?.trim()
  const lines = index ? index.split("\n") : []
  const body =
    lines.length === 0
      ? "(ainda não há memória gravada neste projeto)"
      : lines.slice(0, MEMORY_MAX_LINES).join("\n") +
        (lines.length > MEMORY_MAX_LINES ? "\n[MEMORY.md cortado nas primeiras " + MEMORY_MAX_LINES + " linhas]" : "")
  const text = [
    "Memória persistente deste projeto, compartilhada com o Claude Code. Diretório: " + shown,
    "Os arquivos de memória citados no índice se leem sob demanda, com `read`. Como gravar: as instruções de memória.",
    "",
    "MEMORY.md:",
    body,
  ].join("\n")
  return { key: "memoria", value: capBytes(text, "memória cortada") }
}

// ---------------------------------------------------------------------------------------------
// Regras de `.claude/rules/*.md` com `paths:`

export type Rule = { file: string; name: string; paths: string[]; body: string }

/** Parte `a, b` em itens, sem partir dentro de `{...}`. */
function splitList(text: string): string[] {
  const items: string[] = []
  let depth = 0
  let current = ""
  for (const ch of text) {
    if (ch === "{") depth++
    if (ch === "}") depth = Math.max(0, depth - 1)
    if (ch === "," && depth === 0) {
      items.push(current)
      current = ""
    } else current += ch
  }
  items.push(current)
  return items
}

function unquote(item: string): string {
  const text = item.trim()
  const quoted = text.match(/^(["'])(.*)\1$/)
  return quoted ? quoted[2] : text
}

/** O frontmatter da regra: só a chave `paths`, em lista, em lista de uma linha ou em texto corrido. */
export function parseRule(file: string, name: string, text: string): Rule | undefined {
  const match = text.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/)
  if (!match) return undefined
  const lines = match[1].split(/\r?\n/)
  const at = lines.findIndex((line) => /^paths\s*:/.test(line))
  if (at < 0) return undefined
  const inline = lines[at].replace(/^paths\s*:/, "").trim()
  let paths: string[] = []
  if (inline) {
    const flow = inline.match(/^\[(.*)\]$/)
    paths = splitList(flow ? flow[1] : inline).map(unquote)
  } else {
    for (const line of lines.slice(at + 1)) {
      const item = line.match(/^\s*-\s+(.*)$/)
      if (item) paths.push(unquote(item[1]))
      else if (line.trim() !== "" && !/^\s*#/.test(line)) break
    }
  }
  paths = paths.filter((p) => p !== "")
  if (paths.length === 0) return undefined
  return { file, name, paths, body: match[2].trim() }
}

/** Os `.md` de `<root>/.claude/rules/`, subpastas inclusive, em ordem de nome. */
function ruleFiles(root: string, home: string): { file: string; name: string; text: string }[] {
  const base = join(root, ".claude", "rules")
  const found: { file: string; name: string; text: string }[] = []
  const walk = (dir: string) => {
    let names: string[]
    try {
      names = readdirSync(dir).sort()
    } catch {
      return
    }
    for (const name of names) {
      const path = join(dir, name)
      if (isDir(path)) walk(path)
      else if (name.endsWith(".md") && readable(path, home)) {
        const text = readText(path)
        if (text !== undefined) found.push({ file: path, name: relative(base, path), text })
      }
    }
  }
  walk(base)
  return found
}

/** Lê `.claude/rules/**.md` do projeto; só entram as regras com `paths:`. */
export function loadRules(root: string, home: string = homedir()): Rule[] {
  return ruleFiles(root, home).flatMap(({ file, name, text }) => parseRule(file, name, text) ?? [])
}

/** As outras, sem `paths:`, que o Claude Code carrega na partida: o arquivo e o texto sem o frontmatter. */
export function loadAlwaysRules(root: string, home: string = homedir()): { file: string; body: string }[] {
  return ruleFiles(root, home)
    .filter(({ file, name, text }) => !parseRule(file, name, text))
    .map(({ file, text }) => ({ file, body: text.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, "").trim() }))
    .filter((rule) => rule.body !== "")
}

export function ruleMatches(rule: Rule, relPath: string): boolean {
  return rule.paths.some((glob) => globToRegExp(glob).test(relPath))
}

/** A entrada de uma regra que casou com o arquivo: chave `regra-<nome>`, texto sem o frontmatter. */
export function ruleEntry(rule: Rule, root: string, owner: string = "do projeto"): Entry {
  const shown = relative(root, rule.file)
  const text =
    "Regra " + owner + " (" + shown + "), vale para arquivos que casam com: " + rule.paths.join(", ") + "\n\n" + rule.body
  return { key: keyOf("regra", rule.name.replace(/\.md$/, "")), value: capBytes(text, "regra cortada") }
}

/** Das `rules`, as que casam com os caminhos tocados (absolutos ou relativos à `cwd`) dentro do projeto. */
export function matchRules(rules: Rule[], project: Project, cwd: string, touched: string[]): Rule[] {
  if (rules.length === 0) return []
  const rels = touched
    .map((p) => resolve(cwd, p))
    .filter((abs) => inside(project.root, abs) && !isDir(abs))
    .map((abs) => relative(project.root, abs).split(sep).join("/"))
  return rules.filter((rule) => rels.some((rel) => ruleMatches(rule, rel)))
}

/** As regras do projeto que casam com os caminhos tocados. */
export function rulesFor(project: Project, cwd: string, touched: string[]): Entry[] {
  return matchRules(loadRules(project.root), project, cwd, touched).map((rule) => ruleEntry(rule, project.root))
}

/** Os caminhos que uma ferramenta de arquivo tocou: `path` em read/edit/write; os cabeçalhos do `patch`. */
export function touchedPaths(tool: string, input: unknown): string[] {
  if (typeof input !== "object" || input === null) return []
  const fields = input as Record<string, unknown>
  if (tool === "read" || tool === "edit" || tool === "write") return typeof fields.path === "string" ? [fields.path] : []
  if (tool === "patch" && typeof fields.patchText === "string") {
    return [...fields.patchText.matchAll(/^\*\*\* (?:Add File|Update File|Delete File|Move to):\s*(.+?)\s*$/gm)].map(
      (m) => m[1],
    )
  }
  return []
}

// ---------------------------------------------------------------------------------------------
// CLAUDE.md com @imports

/** Troca por espaços o que está em bloco ou em trecho de código: `@` ali não é import. */
export function maskCode(text: string): string {
  const out: string[] = []
  let fence: string | undefined
  for (const line of text.split("\n")) {
    const mark = line.match(/^\s*(```+|~~~+)/)
    if (fence) {
      if (mark && mark[1][0] === fence[0] && mark[1].length >= fence.length) fence = undefined
      out.push(" ".repeat(line.length))
    } else if (mark) {
      fence = mark[1]
      out.push(" ".repeat(line.length))
    } else out.push(line.replace(/`[^`\n]*`/g, (span) => " ".repeat(span.length)))
  }
  return out.join("\n")
}

/** Os alvos `@caminho` de um texto, na ordem em que aparecem, sem os de código. */
export function importTargets(text: string): string[] {
  const targets: string[] = []
  for (const match of maskCode(text).matchAll(/(?:^|\s)@(\S+)/g)) {
    const target = match[1].replace(/[.,;:!?)\]}"']+$/, "")
    if (target) targets.push(target)
  }
  return targets
}

function resolveImport(target: string, from: string, home: string): string {
  if (target === "~" || target.startsWith("~/")) return join(home, target.slice(1))
  return resolve(dirname(from), target)
}

/** O `@import` que aponta para um `AGENTS.md` que o harness já lê: expandi-lo duplicaria o texto. */
function isNativeImport(target: string, from: string, home: string, native: ReadonlySet<string>): boolean {
  return native.has(realOr(resolveImport(target, from, home)))
}

/**
 * O `CLAUDE.md` ou a regra que é link (ele ou uma pasta no caminho) para fora de `root`, a raiz do repo dele: o
 * mesmo risco do `@import` de fora. O `~/.claude/CLAUDE.md` e as regras do usuário são do dono, e não de repo.
 */
export function linkedOutside(file: string, root: string, home: string): boolean {
  const path = resolve(file)
  if (path === join(home, ".claude", "CLAUDE.md") || inside(join(home, ".claude", "rules"), path)) return false
  return !inside(realOr(root), realOr(path))
}

/** A regra de confiança do pi sobre o import e o link; o OpenCode não a passa. */
export type ImportGate = {
  /** A pasta da sessão é confiável. */
  trusted: boolean
  /** A raiz da cópia de trabalho do `CLAUDE.md`: o que está nela entra com ou sem confiança. */
  root: string
  /** Chamada em cada import de fora dela, para quem pergunta saber o que está em jogo. */
  outside?: (target: string) => void
  /** Chamada quando o próprio arquivo fica de fora por ser link para fora do repo. */
  held?: (file: string) => void
}

/**
 * O `CLAUDE.md` com os `@imports` expandidos: cada arquivo vira um bloco "Contents of <caminho>",
 * o importado logo depois de quem o importou. Import que sai da home é ignorado, com aviso no texto; assim
 * também o que o `deny.json` barra, o que passa de 5 níveis e, com `gate` sem confiança, o que sai do repo (o
 * caminho comparado é o real, também na cadeia e no próprio `file`). Import de arquivo em `native` (caminho real do
 * que o harness já lê) é pulado em silêncio.
 */
export function expandClaudeMd(
  file: string,
  home: string,
  native: ReadonlySet<string> = new Set(),
  gate?: ImportGate,
): string {
  if (!readable(file, home)) return "[arquivo barrado pelo deny.json: " + file + "]"
  const parts: string[] = []
  const seen = new Set<string>()
  const homeReal = realOr(home)
  const rootReal = gate && realOr(gate.root)
  const skipped = (why: string, target: string, path: string) => parts.push("[" + why + ": @" + target + " em " + path + "]")
  const visit = (path: string, depth: number, parent?: string) => {
    const text = readText(path)
    if (text === undefined) return
    seen.add(realOr(path))
    parts.push("Contents of " + path + (parent ? " (imported from " + parent + ")" : "") + ":\n\n" + text.trim())
    for (const target of importTargets(text)) {
      if (isNativeImport(target, path, home, native)) continue
      const next = resolveImport(target, path, home)
      const exists = isFile(next)
      if (!inside(homeReal, realOr(next))) {
        // Fora da home nem o arquivo se lê; avisa se o alvo existe ou se tem cara de caminho (`@../x.md`).
        if (exists || target.includes("/")) skipped("import ignorado, fora da home", target, path)
        continue
      }
      if (!exists || seen.has(realOr(next))) continue
      const denied = readDenied(next, home)
      if (denied === "sim") skipped("import barrado pelo deny.json", target, path)
      else if (denied === "erro") skipped("import deixado de fora, o deny.json não pôde ser conferido", target, path)
      else if (depth >= MAX_IMPORT_DEPTH) skipped("import ignorado, passa de " + MAX_IMPORT_DEPTH + " níveis", target, path)
      else {
        const leaves = rootReal !== undefined && !inside(rootReal, realOr(next))
        if (leaves) gate?.outside?.(target)
        if (leaves && !gate?.trusted) skipped("import ignorado, pasta sem confiança", target, path)
        else visit(next, depth + 1, path)
      }
    }
  }
  visit(file, 0)
  // O link que fica de fora também se percorre: os `@imports` de fora dele entram junto com o "Sim", e a pergunta
  // os cita.
  if (gate && !gate.trusted && linkedOutside(file, gate.root, home)) {
    gate.held?.(file)
    return "[arquivo ignorado, link para fora do repo em pasta sem confiança: " + file + "]"
  }
  return capBytes(parts.join("\n\n"), "CLAUDE.md cortado")
}

/** O texto não tem nada além de `@imports` que o harness já lê (e linhas em branco). */
function onlyNativeImports(text: string, file: string, home: string, native: ReadonlySet<string>): boolean {
  const targets = importTargets(text)
  if (targets.length === 0 || !targets.every((target) => isNativeImport(target, file, home, native))) return false
  let rest = maskCode(text)
  if (rest !== text) return false
  for (const target of targets) rest = rest.replace("@" + target, "")
  return rest.trim() === ""
}

/** Os arquivos de instrução por pasta, na ordem do Claude Code: o `CLAUDE.local.md` vem depois do `CLAUDE.md`. */
export const CLAUDE_FILES = [
  { name: "CLAUDE.md", prefix: "claude-md" },
  { name: "CLAUDE.local.md", prefix: "claude-local-md" },
]

/**
 * Os `CLAUDE.md` e `CLAUDE.local.md` da home até a pasta da sessão (fora da home, só a pasta), o mais geral
 * primeiro e, em cada pasta, o `CLAUDE.md` antes do `CLAUDE.local.md`.
 * O `CLAUDE.md` entra sempre, mesmo com `AGENTS.md` ao lado, que pode ter seção própria; só o `@import`
 * de um `AGENTS.md` em `native` é pulado. Um arquivo que só tem esse import fica de fora.
 */
export function claudeMdEntries(cwd: string, home: string, native: ReadonlySet<string> = new Set()): Entry[] {
  return claudeMdFiles(cwd, home, native).map(({ key, value }) => ({ key, value }))
}

/**
 * O mesmo que `claudeMdEntries`, com o arquivo de cada entrada; `names` diz o que se procura em cada pasta, e
 * `gate`, quando há, vale com a raiz do repo de cada uma.
 */
export function claudeMdFiles(
  cwd: string,
  home: string,
  native: ReadonlySet<string> = new Set(),
  names: typeof CLAUDE_FILES = CLAUDE_FILES,
  gate?: Omit<ImportGate, "root">,
): (Entry & { file: string })[] {
  const start = resolve(cwd)
  const base = resolve(home)
  const chain: string[] = []
  for (let current = start; ; current = dirname(current)) {
    chain.unshift(current)
    if (current === base || dirname(current) === current) break
  }
  const dirs = inside(base, start) ? chain : [start]
  return dirs.flatMap((dir) => {
    const where = inside(base, dir) ? relative(base, dir) : dir
    const whole = gate && { ...gate, root: findProject(dir).root }
    return claudeMdIn(dir, home, native, names, whole).map(({ file, prefix, value }) => ({
      file,
      key: keyOf(prefix, where === "" ? "home" : where),
      value,
    }))
  })
}

/** Os arquivos de instrução de uma pasta, expandidos. */
function claudeMdIn(
  dir: string,
  home: string,
  native: ReadonlySet<string>,
  names: typeof CLAUDE_FILES,
  gate?: ImportGate,
): { file: string; prefix: string; value: string }[] {
  return names.flatMap(({ name, prefix }) => {
    const file = join(dir, name)
    if (!isFile(file)) return []
    const text = readable(file, home) ? readText(file) : undefined
    if (text !== undefined && onlyNativeImports(text, file, home, native)) return []
    return [{ file, prefix, value: expandClaudeMd(file, home, native, gate) }]
  })
}

// ---------------------------------------------------------------------------------------------
// CLAUDE.md de subpasta

/** Os caminhos reais dos arquivos que um texto expandido por `expandClaudeMd` traz. */
export function includedFiles(value: string): string[] {
  return [...value.matchAll(/^Contents of (.+?)(?: \(imported from .+\))?:$/gm)].map((match) => realOr(match[1]))
}

/**
 * As pastas abaixo da sessão até a de cada arquivo tocado, a mais geral primeiro. Vale o caminho real: o link para
 * um arquivo de fora da pasta da sessão não traz nada.
 */
export function foldersBelow(cwd: string, touched: string[]): string[] {
  const start = realOr(cwd)
  const found = new Set<string>()
  for (const path of touched) {
    const file = realDeep(resolve(cwd, path))
    if (!inside(start, file) || isDir(file)) continue
    const chain: string[] = []
    for (let dir = dirname(file); dir !== start && inside(start, dir); dir = dirname(dir)) chain.unshift(dir)
    for (const dir of chain) found.add(dir)
  }
  return [...found]
}

export type Nested = Entry & {
  file: string
  /** A raiz do repo da pasta (`repoOf`): nem sempre o da sessão. */
  repo: string
}

/**
 * Os `CLAUDE.md` e `CLAUDE.local.md` das pastas entre a da sessão e a de cada arquivo tocado, como o Claude Code os
 * carrega. `native` é o que já está no contexto: não se traz de novo. Com `trusted`, o que sai do repo de um deles,
 * por `@import` ou por link, só entra se aquele repo for confiável. Com `only`, só as pastas desse repo.
 */
export function nestedClaudeMd(
  cwd: string,
  home: string,
  touched: string[],
  native: ReadonlySet<string> = new Set(),
  { trusted, only }: { trusted?: (repo: string) => boolean; only?: string } = {},
): Nested[] {
  const start = realOr(cwd)
  const seen = new Set(native)
  const found: Nested[] = []
  for (const dir of foldersBelow(cwd, touched)) {
    const repo = repoOf(dir, start)
    if (only !== undefined && realOr(repo) !== realOr(only)) continue
    const sure = trusted?.(repo)
    const where = relative(start, dir)
    // Sem o resumo, `a-b/c` e `a/b-c` dariam a mesma chave.
    const hash = createHash("sha1").update(where).digest("hex").slice(0, 6)
    // Um arquivo por vez: o que o anterior trouxe não se repete.
    for (const name of CLAUDE_FILES) {
      let held = false
      const gate = sure === undefined ? undefined : { trusted: sure, root: repo, held: () => (held = true) }
      for (const { file, prefix, value } of claudeMdIn(dir, home, seen, [name], gate)) {
        if (!held && seen.has(realOr(file))) continue
        for (const path of includedFiles(value)) seen.add(path)
        found.push({ file, repo, key: keyOf("sub-" + prefix, where + "-" + hash), value })
      }
    }
  }
  return found
}
