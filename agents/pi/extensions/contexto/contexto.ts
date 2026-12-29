// O contexto do Claude Code montado para o pi. O que é comum aos harnesses está em `agents/comum/contexto.ts`;
// aqui fica o que é só do pi: o que ele já leu sozinho e a ordem do que entra. Não importa o pacote do pi, para
// o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que o Node apaga (sem enum nem
// parameter property) e importe com `.ts`.
//
// O `@import` de fora do repo, e o `CLAUDE.md`, o `CLAUDE.local.md` ou a regra de um repo que é link para fora dele,
// só entram em pasta confiável (`agents/pi/confianca.ts`), também o que o próprio pi leu; os do `~/.claude/` e da
// config do pi são do dono. O que o `deny.json` barra não entra, nem o que o próprio pi leu.
//
// O pi lê sozinho, por pasta, só o primeiro entre `AGENTS.override.md`, `AGENTS.md` e `CLAUDE.md`, e não segue
// `@import`. O que o Claude Code carrega na partida e entra aqui: o `~/.claude/CLAUDE.md` e as regras sem `paths:`
// do usuário; o `CLAUDE.md`, o `.claude/CLAUDE.md` e o `CLAUDE.local.md` da home até a pasta, com os `@imports`; as
// regras sem `paths:` do projeto; a memória. As regras com `paths:` entram quando uma ferramenta toca um arquivo.
import { basename, dirname, join, relative, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import {
  claudeMdFiles,
  expandClaudeMd,
  findProject,
  linkedOutside,
  loadAlwaysRules,
  loadRules,
  matchRules,
  memoryDir,
  memoryEntry,
  readable,
  readText,
  realOr,
  ruleEntry,
  touchedPaths,
} from "../../../comum/contexto.ts"
import { trustFile } from "../../confianca.ts"

/** Um arquivo de contexto, na forma do `contextFiles` do pi. */
export type ContextFile = { path: string; content: string }

const CLAUDE_NAME = /^claude(\.local)?\.md$/i

const PER_FOLDER = [
  { name: "CLAUDE.md", prefix: "claude-md" },
  { name: join(".claude", "CLAUDE.md"), prefix: "claude-dir-md" },
  { name: "CLAUDE.local.md", prefix: "claude-local-md" },
]

/** Um `CLAUDE.md` que o pi leu sozinho e é link para fora do repo dele. O da config do pi é do dono. */
function nativeLink(path: string, home: string): boolean {
  if (!CLAUDE_NAME.test(basename(path)) || resolve(dirname(path)) === resolve(dirname(trustFile(home)))) return false
  return linkedOutside(path, findProject(dirname(path)).root, home)
}

/**
 * A lista de arquivos de contexto da sessão em `cwd`, a partir da que o pi montou (`native`): as instruções do
 * usuário, depois o que o pi leu sozinho e não está no resto, depois o projeto. Um `CLAUDE.md` que o pi leu cru sai
 * e volta com os `@imports`; um `AGENTS.md` que ele leu não é importado de novo. `trusted` é a confiança na
 * pasta da sessão.
 */
export function contextFiles(
  cwd: string,
  home: string,
  loaded: readonly ContextFile[],
  trusted: boolean = false,
): ContextFile[] {
  const native = loaded.filter((file) => readable(file.path, home) && (trusted || !nativeLink(file.path, home)))
  const read = new Set(native.filter((file) => !CLAUDE_NAME.test(basename(file.path))).map((file) => realOr(file.path)))
  const seen = new Set<string>()
  const user: ContextFile[] = []
  const project: ContextFile[] = []
  const add = (list: ContextFile[], path: string, content: string, real: string = realOr(path)) => {
    if (seen.has(real)) return
    seen.add(real)
    list.push({ path, content })
  }

  const userMd = join(home, ".claude", "CLAUDE.md")
  if (readText(userMd) !== undefined) add(user, userMd, expandClaudeMd(userMd, home, read))
  for (const rule of loadAlwaysRules(home, home)) add(user, rule.file, rule.body)

  // O aviso de um link que ficou de fora não conta como o destino dele: outro pode trazer o mesmo arquivo.
  const held = new Set<string>()
  const gate = { trusted, held: (file: string) => held.add(file) }
  for (const file of claudeMdFiles(cwd, home, read, PER_FOLDER, gate)) {
    add(project, file.file, file.value, held.has(file.file) ? file.file : undefined)
  }
  const { root } = findProject(cwd)
  for (const rule of loadAlwaysRules(root, home)) {
    if (trusted || !linkedOutside(rule.file, root, home)) add(project, rule.file, rule.body)
  }

  return [...user, ...native.filter((file) => !seen.has(realOr(file.path))), ...project]
}

/** Os `@imports` de fora do repo na cadeia da sessão, os que dependem da confiança. */
export function outsideImports(cwd: string, home: string): string[] {
  const found = new Set<string>()
  claudeMdFiles(cwd, home, new Set(), PER_FOLDER, { trusted: false, outside: (target) => found.add("@" + target) })
  return [...found]
}

/**
 * Os `CLAUDE.md` e as regras de repo que são link para fora dele, os que dependem da confiança, cada um com o
 * destino. Procura até a raiz do disco, como o pi.
 */
export function outsideLinks(cwd: string, home: string): string[] {
  const found = new Set<string>()
  const check = (file: string, root: string) => {
    if (readable(file, home) && linkedOutside(file, root, home) && readText(file) !== undefined) found.add(file)
  }
  for (let dir = resolve(cwd); ; dir = dirname(dir)) {
    const { root } = findProject(dir)
    for (const name of [...PER_FOLDER.map((file) => file.name), "CLAUDE.MD"]) check(join(dir, name), root)
    if (dirname(dir) === dir) break
  }
  const { root } = findProject(cwd)
  for (const rule of [...loadAlwaysRules(root, home), ...loadRules(root, home)]) check(rule.file, root)
  const short = (path: string) => (path.startsWith(home + "/") ? "~" + path.slice(home.length) : path)
  return [...found].map((file) => short(file) + " -> " + short(realOr(file)))
}

/** A memória do projeto, a mesma do Claude Code: o diretório e o `MEMORY.md`. */
export function memory(cwd: string, home: string): string {
  return memoryEntry(memoryDir(home, findProject(cwd)), home).value
}

/** O caminho como o pi o abre: ele aceita `~/` e `file://` no argumento da ferramenta. */
function onDisk(path: string, home: string): string {
  if (path.startsWith("~/")) return join(home, path.slice(2))
  return path.startsWith("file://") ? fileURLToPath(path) : path
}

/**
 * As regras com `paths:`, do usuário e do projeto, que casam com o arquivo que a ferramenta tocou. `file` é o
 * caminho real da regra, para quem chama não a repetir. `trusted` é a confiança na pasta da sessão.
 */
export function pathRules(
  cwd: string,
  home: string,
  tool: string,
  input: unknown,
  trusted: boolean = false,
): { file: string; text: string }[] {
  const touched = touchedPaths(tool, input).map((path) => onDisk(path, home))
  if (touched.length === 0) return []
  const project = findProject(cwd)
  const found = new Map<string, string>()
  // O projeto por último: numa sessão aberta na própria home as duas são a mesma pasta.
  for (const [root, owner] of [[home, "do usuário"], [project.root, "do projeto"]]) {
    for (const rule of matchRules(loadRules(root, home), project, cwd, touched)) {
      if (!trusted && linkedOutside(rule.file, root, home)) continue
      found.set(realOr(rule.file), ruleEntry(rule, root, owner).value)
    }
  }
  return [...found].map(([file, text]) => ({ file, text }))
}

/** O nome curto de um arquivo de regra, para o aviso na tela. */
export function shown(file: string, cwd: string): string {
  const rel = relative(findProject(cwd).root, file)
  return rel.startsWith("..") ? file : rel
}
